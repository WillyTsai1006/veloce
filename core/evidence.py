"""Check typed hypotheses against scalar LLVM anchors and controlled emitter bounds."""
from collections import Counter
import math
import re
import struct

from core.lift import FLOAT_OP, INT_OP, OP, axis as symbolic_axis, expression_index, float_literal, literal, polynomial
from core.schema import Accumulator, Arithmetic, Constant, Index, Load
from core.structure import SSA


def check_hypothesis(hypothesis, analysis, contract):
    if hypothesis.contract != contract:
        raise ValueError("Numerical or ABI contract changed.")
    model = hypothesis.computation
    if model is None:
        if not hypothesis.unresolved:
            raise ValueError("Missing unresolved properties.")
        return
    if hypothesis.operation == "unknown":
        raise ValueError("UNKNOWN cannot authorize typed synthesis.")
    if model.unresolved or hypothesis.unresolved:
        raise ValueError("Unresolved hypothesis properties require fallback.")

    graph = analysis["structure"]
    lines = analysis["structural_ir"].splitlines()
    cited = set(model.evidence_lines)
    relevant = {row["line"] for row in graph["definitions"].values()}
    relevant.update(row["line"] for row in graph["pointer_operations"])
    relevant.update(row["line"] for row in graph["edges"])
    if not cited or any(line < 1 or line > len(lines) or line not in relevant for line in cited):
        raise ValueError("Evidence line is outside relevant scalar LLVM instructions.")

    axes = {a.name: a for a in model.iteration_domain}
    if len(axes) != (3 if contract.layout == "matrix" else 1):
        raise ValueError("Unsupported iteration domain rank.")
    if len({a.phi_line for a in axes.values()}) != len(axes):
        raise ValueError("Two axes cite the same PHI.")
    phis = {p["line"]: p for p in graph["phis"]}
    defs = graph["definitions"]
    argument_line = next((line for line in lines if line.startswith("define ")), "")
    args = re.findall(SSA, argument_line.split("(",1)[-1].split(")",1)[0])
    if len(args) != 4:
        raise ValueError("Scalar IR lacks the supported ABI.")
    n = args[-1]

    def offset(value, depth=0):
        if value == n:
            return 0
        if depth > 5 or value not in defs:
            raise ValueError("Guard bound cannot be traced to n.")
        row = defs[value]["ir"]
        cast = re.search(rf" = (?:zext|sext) (?:nneg )?i\d+ ({SSA}) to i64$", row)
        if cast:
            return offset(cast[1], depth+1)
        op = INT_OP.fullmatch(row)
        if op and op[2] in {"add", "sub"} and re.fullmatch(r"-?\d+", op[4]):
            return offset(op[3], depth+1) + int(op[4]) * (1 if op[2] == "add" else -1)
        raise ValueError("Guard bound cannot be traced to n.")

    symbolic_axes = {}
    for axis in axes.values():
        if not (0 <= axis.lower <= 16 and -16 <= axis.upper_n_offset <= 0):
            raise ValueError("Iteration bounds lie outside the emitter subset.")
        phi = phis.get(axis.phi_line)
        if axis.phi_line not in cited or axis.guard_line not in cited or not phi or " = phi i" not in phi["ir"]:
            raise ValueError("Axis needs cited integer PHI and guard evidence.")
        carries = [r for r in graph["loop_carried"] if r["phi"] == phi["result"]]
        if len(carries) != 1 or len(phi["incoming"]) != 2:
            raise ValueError("Axis PHI lacks a single back-edge and initial value.")
        back = carries[0]["incoming"]
        updated = back["value"]
        step = INT_OP.fullmatch(defs.get(updated, {}).get("ir", ""))
        guard = re.search(rf"^({SSA}) = icmp eq i\d+ {re.escape(updated)}, ({SSA})$",
                          lines[axis.guard_line-1])
        if (not step or step.groups()[1:] != ("add", phi["result"], "1")
                or next(p["value"] for p in phi["incoming"] if p != back) != str(axis.lower)
                or not guard or offset(guard[2]) != axis.upper_n_offset):
            raise ValueError("Axis bounds or step disagree with scalar LLVM.")
        latch = [e for e in graph["edges"] if e["from"] == back["predecessor"]]
        if len(latch) != 2 or latch[-1]["to"] != phi["block"] or not lines[latch[0]["line"]-1].startswith(f"br i1 {guard[1]},"):
            raise ValueError("Guard does not select the declared latch.")
        symbolic_axes[phi["result"]] = symbolic_axis(axis.name)

    def index(value, depth=0):
        if depth > 4 or value.kind == "axis" and value.axis not in axes:
            raise ValueError("Index has an undeclared axis or exceeds depth budget.")
        if value.value is not None and abs(value.value) > 64:
            raise ValueError("Index constant exceeds the emitter subset.")
        for item in value.operands:
            index(item, depth+1)
        return tuple(sorted(polynomial(value).items()))

    index(model.output_index)
    reported_reads, reported_write = set(), []
    load_evidence = {}
    memory = {r["line"]:r for r in graph["pointer_operations"]}
    roots = dict(zip(args[:3], ["a","b","out"], strict=True))

    def symbolic(value, depth=0):
        if depth > 9:
            raise ValueError("Unresolved SSA index.")
        if value == n:
            return Index(kind="size")
        if value in symbolic_axes:
            return symbolic_axes[value]
        if re.fullmatch(r"-?\d+", value):
            return literal(int(value))
        row = defs.get(value, {}).get("ir", "")
        cast = re.search(rf" = (?:zext|sext) (?:nneg )?i\d+ ({SSA}) to i64$", row)
        if cast:
            return symbolic(cast[1], depth+1)
        op = INT_OP.fullmatch(row)
        if op:
            lhs, rhs = (symbolic(x, depth+1) for x in (op[3], op[4]))
            if op[2] == "sub":
                rhs = expression_index("multiply", literal(-1), rhs)
            return expression_index("multiply" if op[2] == "mul" else "add", lhs, rhs)
        raise ValueError("Unresolved SSA index.")

    def pointer_mapping(pointer, depth=0):
        if pointer in roots:
            return roots[pointer], literal(0)
        if depth > 8:
            raise ValueError("Unresolved pointer root.")
        gep = re.search(rf" = getelementptr (?:inbounds )?(float|i8), ptr ({SSA}), i\d+ ({SSA}|-?\d+)$",
                        defs.get(pointer, {}).get("ir", ""))
        if not gep:
            raise ValueError("Unresolved pointer root.")
        root, base = pointer_mapping(gep[2], depth+1)
        if gep[1] == "i8":
            if not re.fullmatch(r"-?\d+", gep[3]) or int(gep[3]) % 4:
                raise ValueError("Unresolved byte offset.")
            change = literal(int(gep[3]) // 4)
        else:
            change = symbolic(gep[3])
        return root, expression_index("add", base, change)

    for access in model.accesses:
        index_key = index(access.index)
        row = memory.get(access.line)
        if (access.line not in cited or not row or row["op"] != ("load" if access.kind == "read" else "store")
                or (access.buffer == "out") != (access.kind == "write")):
            raise ValueError("Read/write evidence disagrees with ABI pointer roots.")
        if not re.search(r"(?:^| = )(load float,|store float )", row["ir"]):
            raise ValueError("Access must cite a scalar f32 memory operation.")
        root, observed_index = pointer_mapping(row["pointer"])
        if root != access.buffer or index(observed_index) != index_key:
            raise ValueError("Index mapping disagrees with cited GEP and pointer root.")
        for name, stride in access.strides.items():
            if name not in axes:
                raise ValueError("Stride refers to an undeclared axis.")
            index(stride)
        if access.kind == "read":
            reported_reads.add((access.buffer, index_key))
            load_evidence[row["ir"].split(" = ", 1)[0]] = (access.buffer, index_key)
        else:
            reported_write.append(index_key)
    if reported_write != [index(model.output_index)]:
        raise ValueError("Expected exactly one matching output footprint.")

    actual_reads, operators = set(), set()
    accum = 0
    def expression(node, depth=0):
        nonlocal accum
        if depth > 8:
            raise ValueError("FP expression exceeds depth budget.")
        if isinstance(node, Arithmetic):
            operators.add(node.kind)
            expression(node.lhs, depth+1)
            expression(node.rhs, depth+1)
        elif isinstance(node, Load):
            actual_reads.add((node.buffer, index(node.index)))
        elif isinstance(node, Accumulator):
            accum += 1
        elif isinstance(node, Constant):
            value = float.fromhex(node.hexadecimal_f32)
            if not math.isfinite(value) or struct.unpack("f", struct.pack("f", value))[0] != value:
                raise ValueError("Constant must be a finite exact f32.")
    expression(model.expression)
    proved_ops = {OP[match[2]] for row in cited if (match := FLOAT_OP.fullmatch(lines[row-1]))}
    if actual_reads != reported_reads or not operators <= proved_ops:
        raise ValueError("Expression operands or operators lack matching evidence.")

    def matches(node, value, carried=None):
        if isinstance(node, Accumulator):
            return carried is not None and carried == value
        if isinstance(node, Load):
            return load_evidence.get(value) == (node.buffer, index(node.index))
        if isinstance(node, Constant):
            if value.startswith("%"):
                return False
            # LLVM hexadecimal float literals encode the exact f32 value in an f64
            # payload; use the same SSA literal parser as the scalar reader.
            return struct.pack("f", float_literal(value)) == struct.pack("f", float.fromhex(node.hexadecimal_f32))
        row = defs.get(value, {})
        actual = FLOAT_OP.fullmatch(row.get("ir", ""))
        return (actual and row["line"] in cited and OP[actual[2]] == node.kind
                and matches(node.lhs, actual[3], carried) and matches(node.rhs, actual[4], carried))

    write = next(a for a in model.accesses if a.kind == "write")
    store_value = re.match(r"store float ([^,]+), ptr ", lines[write.line-1])[1]
    reduction = bool(model.reduction_axes)
    if reduction:
        update = model.expression
        recurrences = [r for r in graph["reduction_candidates"] if r["line"] in cited and r["producer_line"] in cited
                       and r["producer_opcode"] == "fadd" and " = phi float " in lines[r["line"]-1]]
        if (accum != 1 or not isinstance(update, Arithmetic) or update.kind != "add"
                or not (isinstance(update.lhs, Accumulator) ^ isinstance(update.rhs, Accumulator))
                or model.reduction_order != "preserve"
                or len(recurrences) != 1):
            raise ValueError("Ordered zero-seeded additive recurrence requires FP PHI and update evidence.")
        rec = recurrences[0]
        phi = phis[rec["line"]]
        initial = [v["value"] for v in phi["incoming"] if v != rec["incoming"]]
        if initial != ["0.000000e+00"]:
            raise ValueError("Recurrence seed is not positive zero.")
        if not matches(model.expression, rec["incoming"]["value"], rec["phi"]):
            raise ValueError("Expression does not match cited SSA recurrence operands.")
        if hypothesis.operation == "prefix_sum":
            value = rec["phi"] if model.store_before_update else rec["incoming"]["value"]
            if not lines[write.line-1].startswith(f"store float {value}, ptr "):
                raise ValueError("Prefix store phase does not match the recurrence.")
    elif accum or model.store_before_update:
        raise ValueError("An accumulator requires a reduction axis.")
    elif not matches(model.expression, store_value):
        raise ValueError("Expression does not match the cited SSA store operands.")

    # Code generation only consumes the same canonical layouts supported by the deterministic emitter.
    if contract.layout == "matrix":
        row, col, red = axes
        update = model.expression
        if hypothesis.operation != "matrix_multiplication" or model.reduction_axes != [red] or model.store_before_update:
            raise ValueError("Unsupported matrix recurrence.")
        term = update.rhs if isinstance(update.lhs, Accumulator) else update.lhs
        expected_a = {("n",row):1,(red,):1}
        expected_b = ({("n",red):1,(col,):1}, {("n",col):1,(red,):1})
        if not (isinstance(term, Arithmetic) and term.kind == "multiply"
                and isinstance(term.lhs, Load) and isinstance(term.rhs, Load)):
            raise ValueError("Matrix synthesis requires two multiplied input loads.")
        mappings = {v.buffer:polynomial(v.index) for v in (term.lhs,term.rhs)}
        if (mappings.get("a") != expected_a or mappings.get("b") not in expected_b
                or polynomial(model.output_index) != {("n",row):1,(col,):1}
                or any(a.lower or a.upper_n_offset for a in axes.values())):
            raise ValueError("Matrix index is outside supported row-major and transposed layouts.")
    else:
        axis, = axes.values()
        op = hypothesis.operation
        if op == "matrix_multiplication" or reduction != (op in {"reduction","dot_product","prefix_sum"}):
            raise ValueError("Operation and recurrence disagree.")
        if model.store_before_update and op != "prefix_sum":
            raise ValueError("Pre-update write only applies to prefix sum.")
        expected_out = {} if op in {"reduction","dot_product"} else {(axis.name,):1}
        if polynomial(model.output_index) != expected_out:
            raise ValueError("Vector output does not match emitter footprint.")
        for _, terms in actual_reads:
            values = Counter(dict(terms))
            if (set(values) - {(), (axis.name,)} or values[(axis.name,)] != 1
                    or not -axis.lower <= values[()] <= -axis.upper_n_offset):
                raise ValueError("Read falls outside supported affine vector bounds.")
