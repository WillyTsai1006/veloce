from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from pydantic import ValidationError

from core.analyzer import analyze
from core.dispatch import choose_dispatch, dispatch_source
from core.lift import lift
from core.paired import interleave, paired_summary, summarize
from core.schema import Contract, Index, Request
from core.structure import structure
from examples.dataset import source_code
from runtime.toolchain import Toolchain

class StructureTests(TestCase):
    def test_graph_tracks_phi_and_pointer_line(self):
        ir = """define void @kernel(ptr %a) {
entry:
br label %loop
loop:
%i = phi i64 [ 0, %entry ], [ %next, %loop ]
%p = getelementptr float, ptr %a, i64 %i
%v = load float, ptr %p
%next = add i64 %i, 1
br i1 %done, label %exit, label %loop
exit:
ret void
}"""
        graph = structure(ir)
        self.assertEqual(graph["back_edges"], [{"from":"loop","to":"loop","line":9}])
        self.assertEqual(graph["loop_carried"][0]["producer_line"], 8)
        self.assertEqual(graph["pointer_operations"][0]["indices"], ["%i"])
        self.assertEqual(graph["uses"]["%p"], [7])
        self.assertEqual(graph["stride_candidates"][0]["step"], 1)

    def test_index_rejects_untyped_or_unsafe_operand(self):
        with self.assertRaises(ValidationError):
            Index(kind="axis", axis="x; arbitrary()")
        with self.assertRaises(ValidationError):
            Index(kind="add", operands=[Index(kind="size")])

    def test_lift_preserves_expression_and_rejects_gather(self):
        with TemporaryDirectory() as work:
            tool = Toolchain(work)
            contract = Contract()
            model = analyze(tool, source_code("for(int i=0;i<n;++i)out[i]=a[i]-2.f*b[i];"), contract)
            operation, computation = lift(model, contract)
            self.assertEqual(operation, "elementwise")
            self.assertEqual(computation.expression.kind, "subtract")
            self.assertEqual(computation.expression.rhs.kind, "multiply")
            self.assertTrue(computation.evidence_lines)
            gather = analyze(tool, source_code("for(int i=0;i<n;++i)out[i]=a[(i*5+1)%n]*b[i];"), contract)
            self.assertEqual(lift(gather, contract), ("unknown", None))
            conditional = analyze(tool, source_code("for(int i=0;i<n;++i)if(a[i]>0)out[i]=a[i]-b[i];"), contract)
            self.assertEqual(lift(conditional, contract), ("unknown", None))

class FakeRunner:
    def __init__(self):
        self.calls = []
    def execute(self, executable, *args):
        self.calls.append((executable, args))
        value = {"o3.bin":100,"native.bin":95,"alt.bin":50}.get(executable, 100)
        return ("\n".join([str(value)]*13)+"\n").encode()

class PairedTests(TestCase):
    def test_rounds_use_identical_payload_and_shuffle(self):
        names = [{"id":name} for name in ("o3","native","alt")]
        tool = FakeRunner()
        reports, failures, schedule = interleave(tool, Contract(), names, sizes=[11,21])
        self.assertFalse(failures)
        self.assertEqual(len(tool.calls), 5*3*2)
        self.assertTrue(all(call[1][-2:] == (71357,0) for call in tool.calls))
        for value in schedule["execution_order"].values():
            self.assertGreater(len({tuple(order) for order in value}), 1)
        output = paired_summary(reports["alt"]["11"], [reports["o3"]["11"],reports["native"]["11"]])
        self.assertTrue(output["eligible"])
        self.assertEqual(output["minimum_speedup"], 1.9)

    def test_one_slow_round_cannot_be_masked_by_good_median(self):
        candidate = summarize([[value]*13 for value in (50,50,50,50,95)])
        baseline = summarize([[100]*13]*5)
        output = paired_summary(candidate,[baseline,baseline])
        self.assertEqual(output["median_speedup"],2)
        self.assertFalse(output["eligible"])

class DispatchTests(TestCase):
    def test_standalone_dispatch_source_compiles_and_uses_exact_size(self):
        for language, extension, standard in (("cpp", "cpp", "c++20"), ("c", "c", "c17")):
            with self.subTest(language=language), TemporaryDirectory() as work:
                fallback = source_code("for(int i=0;i<n;++i)out[i]=10.f;", language)
                candidate = {"id":"alt", "source":source_code("for(int i=0;i<n;++i)out[i]=42.f;", language)}
                dispatcher = dispatch_source(fallback, {4:candidate}, language)
                tool = Toolchain(work)
                source = dispatcher + """
int main(int argc, char** argv) {
    float a[5]={0}, b[5]={0}, out[5]={0};
    int n = argv[1][0]-'0';
    kernel(a,b,out,n);
    return out[0] == (n==4?42.f:n?10.f:0.f) ? 0 : 1;
}
"""
                (Path(work)/f"dispatch.{extension}").write_text(source)
                tool.compile(["-x", "c" if language=="c" else "c++", f"-std={standard}",
                              "-O3", f"/work/dispatch.{extension}", "-o", "/work/dispatch.bin"])
                for n in (0,3,4,5):
                    tool.execute("dispatch.bin", n)

    def test_no_eligible_workload_uses_baseline(self):
        request = Request(source=source_code("out[0]=0.f;"), selection="adaptive")
        timing = summarize([[100]*13]*5)
        benchmark = {str(n): timing for n in (63,1024,16381)}
        rows = [{"id": name, "benchmark": benchmark, "status": "BENCHMARK_COMPLETED"} for name in ("o3","native")]
        rows.append({"id":"alternative-1","status":"CORRECTNESS_FAILED"})
        report={"winner":"o3"}
        choose_dispatch(None,request,rows,report,lambda *args: self.fail("Dispatcher was emitted"))
        self.assertEqual(report["winner"],"o3")
        self.assertEqual(report["dispatch"]["routes"],{})

    def test_retested_exact_route_and_independent_fallback_sizes(self):
        request = Request(source=source_code("out[0]=0.f;"), selection="adaptive")
        baseline = summarize([[100]*13]*5)
        alternative = summarize([[50]*13]*5)
        training = (63,1024,16381)
        rows = [{"id": name,"source":request.source,"flags":["-O3"],"status":"BENCHMARK_COMPLETED",
                 "benchmark": {str(n):baseline for n in training}} for name in ("o3","native")]
        rows.append({"id":"alt","source":request.source,"isa":[],"status":"BENCHMARK_COMPLETED",
                     "paired":{"63":{"eligible":True,"minimum_speedup":2}}})
        report={"winner":"o3"}
        def runner(name, proposal, flags, generation, iteration):
            self.assertIn("case 63:",proposal.source)
            rows.append({"id":name, "status":"VALIDATION_PASSED"})
        def trial(tool, contract, trial_rows, sizes, order_seed):
            self.assertEqual(sizes,[63,64,1024,1025,16381,16382])
            result = {r["id"]:{str(n): (alternative if n == 63 and r["id"] in {"alt","dispatch"} else baseline)
                              for n in sizes} for r in trial_rows}
            return result,{},{}
        with patch("core.dispatch.interleave", trial):
            choose_dispatch(None,request,rows,report,runner)
        self.assertEqual(report["winner"],"dispatch")
        self.assertEqual(report["dispatch"]["routes"],{"63":"alt"})
        self.assertEqual(report["dispatch"]["measurements"]["64"]["paired_delta_ns"],0)

class ProcessLifecycleTests(TestCase):
    def test_supervisor_reaps_adopted_descendant(self):
        helper = Path(__file__).resolve().parents[1] / "runtime/reap.py"
        # The root of the test process exits immediately. The adopted child must be waited on.
        command = "import os,time; pid=os.fork(); os._exit(0) if pid else (time.sleep(.10), print(os.getpid(),flush=True))"
        observed = subprocess.check_output([sys.executable, str(helper), "--", sys.executable, "-c", command],
                                           text=True, timeout=3)
        pid = int(observed.strip())
        self.assertFalse(Path(f"/proc/{pid}").exists())
