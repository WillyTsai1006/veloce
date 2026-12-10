import copy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from api.app import app
from core.analyzer import analyze
from core.diagnostics import break_even, optimization_diagnostics
from core.evidence import check_hypothesis
from core.lift import lift
from core.schema import Contract, Request, TypedHypothesis
from core.semantics import recover
from examples.dataset import dataset, source_code
from runtime.llm_client import ProviderError
from runtime.toolchain import Toolchain


class TypedRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        example = dataset()["elementwise-1"]
        cls.req = Request(source=example["source"], contract=example["contract"], mode="hybrid")
        with TemporaryDirectory() as work:
            tool = Toolchain(work)
            cls.analysis = analyze(tool, cls.req.source, cls.req.contract)
            cls.unknown = analyze(tool, source_code("for(int i=0;i<n;++i)out[i]=a[b[i]>0?i:0];"), Contract())
        operation, computation = lift(cls.analysis, cls.req.contract)
        cls.hypothesis = TypedHypothesis(operation=operation, computation=computation.model_copy(update={"unresolved": []}), unresolved=[], contract=cls.req.contract)

    def test_anchored_typed_hypothesis(self):
        check_hypothesis(self.hypothesis, self.analysis, self.req.contract)
        provider = Mock()
        provider.infer.return_value = self.hypothesis
        provenance = {}
        model, _ = recover(self.analysis, self.req.model_copy(update={"mode": "live"}), provider, provenance)
        self.assertIsNotNone(model.computation)
        self.assertTrue(provenance["accepted_for_testing"])

    def test_hybrid_can_adopt_checked_hypothesis_after_lift_abstains(self):
        provider = Mock()
        provider.infer.return_value = self.hypothesis
        with patch("core.semantics.lift_with_reason", return_value=("unknown", None, "fixture abstention")):
            model, _ = recover(self.analysis, self.req, provider, provenance := {})
        provider.infer.assert_called_once()
        self.assertEqual(model.operation, "elementwise")
        self.assertTrue(provenance["accepted_for_testing"])

    def test_reject_expression_with_swapped_nonidentical_ssa_tree(self):
        payload = self.hypothesis.model_dump()
        expression = payload["computation"]["expression"]
        expression["lhs"], expression["rhs"] = expression["rhs"], expression["lhs"]
        with self.assertRaisesRegex(ValueError, "SSA store operands"):
            check_hypothesis(TypedHypothesis.model_validate(payload), self.analysis, self.req.contract)

    def test_reject_axis_evidence_contract_and_pointer(self):
        payload = self.hypothesis.model_dump()
        for path, changed, message in (
            (("computation", "output_index", "operands", 1, "axis"), "x999", "undeclared axis"),
            (("computation", "evidence_lines"), [9000], "outside relevant"),
            (("contract", "mode"), "relaxed", "contract changed"),
            (("computation", "accesses", 0, "buffer"), "out", "Read/write"),
        ):
            with self.subTest(path=path):
                data = copy.deepcopy(payload)
                owner = data
                for key in path[:-1]:
                    owner = owner[key]
                owner[path[-1]] = changed
                with self.assertRaisesRegex(ValueError, message):
                    check_hypothesis(TypedHypothesis.model_validate(data), self.analysis, self.req.contract)

    def test_hybrid_skips_known_and_keeps_unknown_on_provider_failure(self):
        provider = Mock()
        provider.infer.side_effect = ProviderError("fixture failure")
        provenance = {}
        recover(self.analysis, self.req, provider, provenance)
        provider.infer.assert_not_called()
        model, _ = recover(self.unknown, self.req, provider, provenance := {})
        provider.infer.assert_called_once()
        self.assertEqual(model.operation, "unknown")
        self.assertEqual(provenance["inference"], "failed")
        recover(self.unknown, self.req, None, provenance := {})
        self.assertEqual(provenance["inference"], "BLOCKED")

    def test_paid_web_inference_requires_opt_in_and_loopback(self):
        with patch("api.app.configured", return_value=True):
            response = TestClient(app).post("/api/run", json=self.req.model_dump())
        self.assertEqual(response.status_code, 403)


class DecisionEvidenceTests(unittest.TestCase):
    def test_cost_needs_adopted_paired_evidence(self):
        timings = {k: {"48": {"run_medians_ns": v}} for k, v in (
            ("o3", [400,400]), ("native", [500,500]), ("x", [200,200]))}
        candidate = {"id":"x", "status":"ACCEPTED", "paired":{"48":{"eligible": True}}}
        report = {"winner":"x", "candidates":[candidate], "total_seconds":0.000001,
                  "benchmark_sessions":[{"timings":timings}]}
        self.assertEqual(break_even(report)["sizes"]["48"]["estimated_calls"], 5)
        candidate["paired"]["48"]["eligible"] = False
        self.assertEqual(break_even(report)["sizes"], {})
        report["winner"] = "o3"
        self.assertEqual(break_even(report)["sizes"], {})

    def test_diagnostics_separate_measured_failure_and_unknown_cause(self):
        report = {"semantic_provenance": {}, "semantic_ir": {"computation": None},
                  "analysis":{"remarks": ""}, "contract":{"mode":"strict"},
                  "candidates":[{"id":"wrong","status":"CORRECTNESS_FAILED","reason":"Mismatch"}],
                  "winner":"native", "selection_reason":"Baseline retained."}
        categories = {row["code"]: row["level"] for row in optimization_diagnostics(report)}
        self.assertEqual(categories["DIFFERENTIAL_FAILURE"], "CONFIRMED")
        self.assertEqual(categories["COMPILER_FALLBACK"], "CONFIRMED")
        self.assertEqual(categories["MICROARCHITECTURAL_CAUSE"], "UNKNOWN")
