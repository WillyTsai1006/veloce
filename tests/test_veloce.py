from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.app import app
from core.analyzer import analyze, anonymize
from core.lift import lift
from core.evaluate import compare, rank
from core.hardware import discover
from core.schema import Contract, Proposal, Request, TypedHypothesis
from core.semantics import heuristic
from examples.dataset import dataset, source_code
from runtime.export import bundle
from runtime.llm_client import OpenAIProvider, ProviderError
from runtime.pipeline import pipeline
from runtime.toolchain import ExecutionError, Toolchain

class SchemaTests(unittest.TestCase):
    def test_contract_bounds(self):
        for invalid in ({"atol": -1}, {"rtol": float("nan")}, {"layout": "unknown"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                Contract.model_validate(invalid)

    def test_proposal_rejects_unknown_flags(self):
        with self.assertRaises(ValidationError):
            Proposal(source="x", strategy="x", isa=["avx9"])

    def test_semantic_unknown(self):
        result = heuristic({"anonymized_ir": "", "features": {"instruction_histogram": {}}}, Contract())
        self.assertEqual(result.operation, "unknown")
        with self.assertRaises(ValidationError):
            type(result).model_validate({**result.model_dump(), "operation": "invalid"})

    def test_anonymization(self):
        source = '; ModuleID = "prefix_sum"\nsource_filename = "answer.cpp"\ndefine void @answer(ptr %array) {\nloop:\n br label %loop, !llvm.loop !9\n ret void\n}\n!9 = !{!9}'
        output = anonymize(source)
        for text in ("answer", "prefix_sum", "array", "!9", "loop"):
            self.assertNotIn(text, output)
        self.assertRegex(output, r"%s\d+")

    def test_hardware_schema_values(self):
        profile = discover()
        self.assertTrue(profile["architecture"])
        self.assertGreaterEqual(profile["cpu"]["logical_cores"], profile["cpu"]["thread_budget"])
        self.assertGreater(profile["cpu"]["thread_budget"], 0)
        self.assertIsInstance(profile["cpu"]["isa"], list)
        self.assertIn("limits", profile)

    def test_strict_signed_zero_and_relaxed_tolerance(self):
        packed = lambda value: struct.pack("=f", value)
        self.assertEqual(compare(packed(-0.0), packed(0.0), Contract())[0], 1)
        relaxed = Contract(mode="relaxed", atol=0.001, rtol=0)
        self.assertEqual(compare(packed(1.0), packed(1.0005), relaxed)[0], 0)
        self.assertEqual(compare(packed(1.0), packed(1.01), relaxed)[0], 1)

    def test_relaxed_nonfinite(self):
        nan, neg_inf, pos_inf = [struct.pack("=f", x) for x in (float("nan"), float("-inf"), float("inf"))]
        self.assertEqual(compare(nan, nan, Contract(mode="relaxed"))[0], 0)
        self.assertEqual(compare(neg_inf, pos_inf, Contract(mode="relaxed"))[3], 1)

    def test_selection_requires_repeatable_margin(self):
        def candidate(identifier, median, stable=True):
            return {"id": identifier, "status": "BENCHMARK_COMPLETED",
                    "generation": "conventional compiler" if identifier in {"o3", "native"} else "live inference",
                    "benchmark": {"8": {"median_ns": median, "stable": stable, "run_medians_ns": [median, median]}}}
        o3, native = candidate("o3", 12), candidate("native", 10)
        near, noisy, good = candidate("near", 9.8), candidate("noisy", 5, False), candidate("good", 8)
        self.assertEqual(rank([o3, native, near, noisy])[0], "native")
        self.assertEqual(noisy["status"], "INCONCLUSIVE")
        self.assertEqual(near["status"], "REJECTED")
        self.assertEqual(rank([o3, native, near, noisy, good])[0], "good")
        self.assertEqual(good["status"], "ACCEPTED")
        self.assertEqual(native["status"], "BENCHMARK_COMPLETED")

    def test_unoptimized_reference_is_last_fallback(self):
        original = {"id": "o0", "status": "BENCHMARK_COMPLETED", "benchmark": {"1": {}}}
        failed = {"id": "native", "status": "CORRECTNESS_FAILED"}
        winner, reason = rank([original, failed])
        self.assertEqual(winner, "o0")
        self.assertIn("unoptimized", reason)
        self.assertEqual(original["status"], "ACCEPTED")

class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.payloads.append(json.loads(payload))
        message = self.server.messages.pop(0)
        if message == "slow":
            time.sleep(1.25)
        if message == 429:
            self.send_response(429)
            self.end_headers()
            return
        body = json.dumps({"choices": [{"message": {"content": message}}],
                           "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}).encode()
        self.send_response(200)
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

class ProviderTests(unittest.TestCase):
    def invoke(self, messages, callback, **env):
        with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
            server.messages = messages
            server.payloads = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {"LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1", "LLM_MODEL": "protocol-test",
                          "LLM_API_KEY": "local-test-value", "LLM_MAX_RETRIES": "1", **env}
                with patch.dict(os.environ, config):
                    return callback(server)
            finally:
                server.shutdown()
                thread.join()

    def test_retry_and_structured_usage(self):
        def check(server):
            provider = OpenAIProvider(2)
            candidate = provider.infer("test", {"ir": "%s1"}, Proposal)
            self.assertEqual(candidate.strategy, "scalar")
            self.assertEqual(len(server.payloads), 2)
            self.assertEqual(provider.events[0]["outcome"], "HTTP 429")
            self.assertEqual(provider.events[1]["usage"]["total_tokens"], 8)
            self.assertEqual(provider.events[0]["request_sha256"], provider.events[1]["request_sha256"])
            self.assertNotIn("local-test-value", str(provider.events))
        self.invoke([429, '{"source":"int x;", "strategy":"scalar"}'], check)

    def test_invalid_response_and_budget(self):
        def check(server):
            provider = OpenAIProvider(1)
            with self.assertRaisesRegex(ProviderError, "budget"):
                provider.infer("test", {}, Proposal)
            self.assertEqual(provider.events[0]["outcome"], "structured response invalid")
            self.assertEqual(len(server.payloads), 1)
        self.invoke(['{"unknown":true}'], check)

    def test_provider_timeout(self):
        def check(server):
            with self.assertRaisesRegex(ProviderError, "timed out"):
                OpenAIProvider().infer("test", {}, Proposal)
        self.invoke(["slow"], check, LLM_TIMEOUT="1", LLM_MAX_RETRIES="0")

    def test_mock_service_exercises_full_refinement_protocol(self):
        example = dataset()["elementwise-1"]
        contract = Contract.model_validate(example["contract"])
        with TemporaryDirectory() as folder:
            analysis = analyze(Toolchain(Path(folder)), example["source"], contract)
        operation, computation = lift(analysis, contract)
        semantic = TypedHypothesis(operation=operation, contract=contract, computation=computation.model_copy(update={"unresolved": []}), unresolved=[])
        incorrect = Proposal(source=source_code("out[0] = 16.f;"), strategy="fixture mismatch")
        corrected = Proposal(source=source_code("for(int i=0;i<n;++i)out[i]=b[i]+a[i]*b[i];"),
                             strategy="fixture correction")
        def check(server):
            report = pipeline(Request(source=example["source"], contract=contract, mode="live", budget=3,
                                      rounds=1, inference_budget=3))
            messages = [json.loads(p["messages"][-1]["content"])["inputs"] for p in server.payloads]
            self.assertEqual(len(messages), 3)
            self.assertNotIn("original", messages[0])
            self.assertNotIn("@kernel", messages[0]["llvm_ir"])
            self.assertIn("original", messages[1])
            self.assertTrue(any(c["status"] == "CORRECTNESS_FAILED" for c in messages[2]["feedback"]))
            self.assertEqual([c["id"] for c in report["candidates"]][-2:], ["live-0", "live-1"])
            self.assertEqual(report["candidates"][-1]["validation"]["failed_cases"], 0)
        self.invoke([semantic.model_dump_json(), incorrect.model_dump_json(), corrected.model_dump_json()], check)

class NativeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        example = dataset()["matrix_multiplication-1"]
        cls.example = example
        cls.request = Request(source=example["source"], contract=example["contract"], negative_control=True)
        cls.report = pipeline(cls.request)

    def test_clang_output_and_candidate_validation(self):
        self.assertIn("define", self.report["analysis"]["llvm_ir"])
        self.assertIn("kernel", self.report["analysis"]["assembly"])
        self.assertEqual(self.report["semantic_ir"]["operation"], "matrix_multiplication")
        candidates = {candidate["id"]: candidate for candidate in self.report["candidates"]}
        for key in ("o0", "o3", "native"):
            self.assertTrue(candidates[key]["compiled"])
            self.assertEqual(candidates[key]["validation"]["failed_cases"], 0)
            self.assertEqual(candidates[key]["ubsan"]["failed_cases"], 0)
            self.assertEqual(set(candidates[key]["benchmark"]), {"15", "48", "95"})
        self.assertEqual(candidates["negative"]["status"], "CORRECTNESS_FAILED")
        self.assertGreater(candidates["negative"]["validation"]["failed_cases"], 0)
        self.assertEqual(candidates[self.report["winner"]]["status"], "ACCEPTED")

    def test_exported_kernel_compiles(self):
        with ZipFile(io.BytesIO(bundle(self.report))) as archive, TemporaryDirectory() as work:
            manifest = json.loads(archive.read("reproducibility.json"))
            self.assertIn("benchmark.csv", archive.namelist())
            self.assertIsNone(archive.testzip())
            Path(work, "accepted.cpp").write_bytes(archive.read("accepted.cpp"))
            Toolchain(work).compile(["-std=c++20", *manifest["compiler_flags"], "-c",
                                     "/work/accepted.cpp", "-o", "/work/accepted.o"])
            self.assertGreater(Path(work, "accepted.o").stat().st_size, 0)

    def test_invalid_source_and_wrong_abi(self):
        with self.assertRaises(ExecutionError):
            pipeline(Request(source="invalid source"), optimize=False)
        with self.assertRaisesRegex(ValueError, "Define void kernel"):
            pipeline(Request(source='extern "C" void kernel(const double *, const float *, float *, int) {}'), optimize=False)

    def test_runtime_timeout_and_environment(self):
        with TemporaryDirectory() as work:
            Path(work, "probe.c").write_text(
                '#include <stdlib.h>\n#include <stdio.h>\nint main(int argc, char **argv) {'
                'if(argc>1){for(;;){}} puts(getenv("VELOCE_TEST_MARKER")?"leaked":"isolated");}'
            )
            tool = Toolchain(work, timeout=2)
            tool.compile(["-O0", "/work/probe.c", "-o", "/work/probe"])
            with patch.dict(os.environ, {"VELOCE_TEST_MARKER": "sentinel"}):
                self.assertEqual(tool.execute("probe").strip(), b"isolated")
            with self.assertRaises(ExecutionError) as error:
                tool.execute("probe", "loop")
            self.assertEqual(error.exception.status, "TIMEOUT")

    def test_sandbox_fails_closed(self):
        with patch.dict(os.environ, {"VELOCE_CLANG": "/missing-clang"}):
            with self.assertRaises(ExecutionError) as error:
                pipeline(self.request, optimize=False)
            self.assertEqual(error.exception.status, "EXECUTION_BLOCKED")

    def test_c_abi_and_unknown(self):
        sample = dataset()["unknown-2"]
        report = pipeline(Request(source=sample["source"], contract=sample["contract"]), optimize=False)
        self.assertEqual(report["contract"]["language"], "c")
        self.assertEqual(report["semantic_ir"]["operation"], "unknown")

    def test_relaxed_custom_kernel(self):
        report = pipeline(Request(source=source_code("for(int i=0;i<n;++i)out[i]=a[i]+b[i];"),
                                  contract=Contract(mode="relaxed"), budget=0))
        self.assertTrue(report["winner"])
        self.assertEqual(report["candidates"][0]["validation"]["contract"]["mode"], "relaxed")

    def test_missing_recorded_artifact(self):
        with self.assertRaisesRegex(ValueError, "No recorded analysis"):
            pipeline(Request(source=source_code("out[0] = 17.f;"), mode="recorded"), optimize=False)

    def test_api_async_job_and_export(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/").status_code, 200)
            self.assertIn("matrix_multiplication-1", client.get("/api/examples").json())
            response = client.post("/api/run?optimize=false", json=self.request.model_dump())
            self.assertEqual(response.status_code, 202)
            job = response.json()["job"]
            for _ in range(60):
                state = client.get(f"/api/jobs/{job}").json()
                if state["status"] != "running":
                    break
                time.sleep(.1)
            self.assertEqual(state["status"], "complete")
            data = client.get(f"/api/jobs/{job}/export")
            self.assertEqual(data.status_code, 200)
            self.assertIn("original.ll", ZipFile(io.BytesIO(data.content)).namelist())
            self.assertEqual(client.get("/api/jobs/missing").status_code, 404)

if __name__ == "__main__":
    unittest.main()
