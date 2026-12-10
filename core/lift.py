"""Recognize a finite scalar LLVM subset. Unmatched expressions remain unresolved."""
from collections import Counter
import re
import struct

from core.schema import Access, Accumulator, Arithmetic, Axis, Computation, Constant, Index, Load
from core.structure import SSA

INT_OP = re.compile(rf"^({SSA}) = (add|sub|mul) (?:\w+ )*i\d+ ({SSA}|-?\d+), ({SSA}|-?\d+)$")
FLOAT_OP = re.compile(rf"^({SSA}) = (fadd|fsub|fmul|fdiv) float ([^,]+), (\S+)$")
ALLOWED = {"add", "sub", "mul", "phi", "icmp", "zext", "sext", "trunc", "br", "ret",
           "getelementptr", "load", "store", "fadd", "fmul", "fsub", "fdiv"}
OP = {"fadd": "add", "fsub": "subtract", "fmul": "multiply", "fdiv": "divide"}

def float_literal(value):
    return struct.unpack(">d", bytes.fromhex(value[2:]))[0] if value.startswith("0x") else float(value)

def literal(value):
    return Index(kind="constant", value=value)

def axis(name):
    return Index(kind="axis", axis=name)

def expression_index(kind, lhs, rhs):
    return Index(kind=kind, operands=[lhs, rhs])

def polynomial(value):
    if value.kind == "constant":
        return {(): value.value} if value.value else {}
    if value.kind in {"axis", "size"}:
        return Counter({(value.axis if value.kind == "axis" else "n",): 1})
    lhs, rhs = (polynomial(x) for x in value.operands)
    result = lhs.copy()
    if value.kind == "add":
        for key, value in rhs.items():
            result[key] = result.get(key, 0) + value
    else:
        result.clear()
        for a, a_factor in lhs.items():
            for b, b_factor in rhs.items():
                key = tuple(sorted(a+b))
                result[key] = result.get(key, 0) + a_factor*b_factor
    return {k: v for k, v in result.items() if v}

def lift_with_reason(analysis, contract):
    try:
        operation, computation = _lift(analysis, contract)
        return operation, computation, None
    except ValueError as error:
        return "unknown", None, str(error)
    except (KeyError, StopIteration, TypeError, IndexError, OverflowError):
        return "unknown", None, "Unsupported or incomplete scalar instruction pattern"


def lift(analysis, contract):
    operation, computation, _ = lift_with_reason(analysis, contract)
    return operation, computation

def _lift(analysis, contract):
    ir = analysis["structural_ir"]
    graph = analysis["structure"]
    defs = graph["definitions"]
    signature = next(line for line in ir.splitlines() if line.startswith("define "))
    signature_arguments = signature.split("(", 1)[1].split(")", 1)[0]
    a, b, out, n = re.findall(SSA, signature_arguments)
    pointers = {a: "a", b: "b", out: "out"}
    if (any(e["to"] not in graph["blocks"] for e in graph["edges"])
            or any(row["op"] not in ALLOWED for row in defs.values())
            or any(" = load volatile " in line or " = load atomic " in line for line in ir.splitlines())
            or any(line.lstrip().startswith(("call ", "tail call ", "store volatile", "store atomic", "fence "))
                   for line in ir.splitlines())):
        raise ValueError("Unsupported instruction")
    conditional_branches = [line for line in ir.splitlines() if line.startswith("br i1 ")]
    if len(conditional_branches) != (2 if contract.layout == "vector" else 4):
        raise ValueError("Noncanonical control-flow guard count")
    evidence = set()
    indices = {}
    axes = []
    phis = {p["result"]: p for p in graph["phis"]}

    def index(value, depth=0):
        if depth > 16:
            raise ValueError("Unresolved index")
        if value == n:
            return Index(kind="size")
        if value in indices:
            return indices[value]
        if re.fullmatch(r"-?\d+", value):
            return literal(int(value))
        row = defs[value]
        evidence.add(row["line"])
        integer = INT_OP.fullmatch(row["ir"])
        if integer:
            _, op, a_value, b_value = integer.groups()
            lhs, rhs = (index(x, depth+1) for x in (a_value, b_value))
            if op == "sub":
                rhs = expression_index("multiply", literal(-1), rhs)
            return expression_index("multiply" if op == "mul" else "add", lhs, rhs)
        cast = re.search(rf" = (?:zext|sext) (?:nneg )?i\d+ ({SSA}) to i64$", row["ir"])
        if cast:
            return index(cast[1], depth+1)
        raise ValueError("Unsupported index arithmetic")

    for carried in graph["loop_carried"]:
        phi = phis[carried["phi"]]
        if not re.search(r" = phi i(?:32|64) ", phi["ir"]):
            continue
        incoming = carried["incoming"]
        initial = next(p["value"] for p in phi["incoming"] if p != incoming)
        update = INT_OP.fullmatch(defs[incoming["value"]]["ir"])
        if not update or update.groups()[1:] != ("add", phi["result"], "1"):
            raise ValueError("Unsupported induction step")
        exits = [e for e in graph["edges"] if e["from"] == incoming["predecessor"]]
        if len(exits) != 2 or exits[-1]["to"] != phi["block"]:
            raise ValueError("Unsupported loop exit")
        branch = ir.splitlines()[exits[0]["line"]-1]
        test = re.match(rf"br i1 ({SSA}),", branch)
        guard = defs[test[1]]
        bound = re.search(rf" = icmp eq i\d+ {re.escape(incoming['value'])}, ({SSA}|-?\d+)$", guard["ir"])
        if not bound:
            # Clang can commute or share an induction variable. This PHI cannot supply bounds.
            continue
        terms = polynomial(index(bound[1]))
        if terms.get(("n",)) != 1 or set(terms)-{("n",), ()}:
            raise ValueError("Unrecognized symbolic bound")
        name = f"x{len(axes)}"
        start = int(initial)
        offset = terms.get((), 0)
        axes.append(Axis(name=name, lower=start, upper_n_offset=offset, phi_line=phi["line"], guard_line=guard["line"]))
        indices[phi["result"]] = axis(name)
        evidence.update((phi["line"], guard["line"], carried["producer_line"], exits[0]["line"]))
    if not axes:
        raise ValueError("No bounded induction variable")
    # Resolve parallel integer PHIs that advance in lockstep within a recognized loop.
    for carried in graph["loop_carried"]:
        phi = phis[carried["phi"]]
        if phi["result"] in indices or " = phi i" not in phi["ir"]:
            continue
        incoming = carried["incoming"]
        base = next((x for x in axes if any(p["line"] == x.phi_line and p["block"] == phi["block"] for p in phis.values())), None)
        update = INT_OP.fullmatch(defs[incoming["value"]]["ir"])
        if base and update and update.groups()[1:] == ("add", phi["result"], "1"):
            initial = int(next(p["value"] for p in phi["incoming"] if p != incoming))
            indices[phi["result"]] = expression_index("add", axis(base.name), literal(initial-base.lower))
            evidence.add(phi["line"])
    entries = [row for row in defs.values() if re.search(rf" = icmp sgt i32 {re.escape(n)}, -?\d+$", row["ir"])]
    threshold = max(x.lower-x.upper_n_offset for x in axes)
    if len(entries) != 1 or int(entries[0]["ir"].rsplit(", ", 1)[1]) != threshold:
        raise ValueError("Missing size guard")
    guard_symbol = entries[0]["ir"].split(" = ", 1)[0]
    if not conditional_branches[0].startswith(f"br i1 {guard_symbol},"):
        raise ValueError("Unsupported entry control-flow")
    evidence.add(entries[0]["line"])
    accesses = []

    def pointer(value, depth=0):
        if depth > 8:
            raise ValueError("Pointer chain too deep")
        if value in pointers:
            return pointers[value], literal(0)
        row = defs[value]
        evidence.add(row["line"])
        gep = re.search(rf" = getelementptr (?:inbounds )?(float|i8), ptr ({SSA}), i\d+ ({SSA}|-?\d+)$", row["ir"])
        if not gep:
            raise ValueError("Unresolved GEP")
        base, offset = pointer(gep[2], depth+1)
        if gep[1] == "i8":
            byte_offset = int(gep[3])
            if byte_offset % 4:
                raise ValueError("Non-float byte offset")
            move = literal(byte_offset//4)
        else:
            move = index(gep[3])
        return base, expression_index("add", offset, move)

    carries = [r for r in graph["reduction_candidates"] if " = phi float " in phis[r["phi"]]["ir"]]
    if len(carries) > 1:
        raise ValueError("Multiple floating point carries")
    carry = carries[0] if carries else None
    if carry and not all(p == carry["incoming"] or (not p["value"].startswith("%") and float(p["value"]) == 0.0
                        and not p["value"].startswith("-")) for p in phis[carry["phi"]]["incoming"]):
        raise ValueError("Nonzero seed")

    def expr(value, depth=0):
        if depth > 12:
            raise ValueError("Expression too deep")
        if carry and value == carry["phi"]:
            return Accumulator()
        if not value.startswith("%"):
            return Constant(hexadecimal_f32=float_literal(value).hex())
        row = defs[value]
        evidence.add(row["line"])
        arithmetic = FLOAT_OP.fullmatch(row["ir"])
        if arithmetic:
            return Arithmetic(kind=OP[arithmetic[2]], lhs=expr(arithmetic[3], depth+1), rhs=expr(arithmetic[4], depth+1))
        load = re.search(rf" = load float, ptr ({SSA})(?:,|$)", row["ir"])
        if load:
            buffer, address = pointer(load[1])
            accesses.append(Access(buffer=buffer, kind="read", index=address, line=row["line"]))
            return Load(buffer=buffer, index=address)
        raise ValueError("Unresolved FP expression")

    stores = [x for x in graph["pointer_operations"] if x["op"] == "store"]
    if len(stores) != 1:
        raise ValueError("Noncanonical store count")
    store = stores[0]
    stored = re.search(rf"^store float ({SSA}), ptr ", store["ir"])[1]
    buffer, output = pointer(store["pointer"])
    if buffer != "out":
        raise ValueError("Store to input")
    evidence.add(store["line"])
    exclusive = False
    if carry:
        update_value = carry["incoming"]["value"]
        exclusive = stored == carry["phi"] and contract.layout == "vector" and bool(polynomial(output))
        if stored != update_value and not exclusive:
            if (stored not in phis or {p["value"] for p in phis[stored]["incoming"]} != {update_value, "0.000000e+00"}
                    or polynomial(output)):
                raise ValueError("Unproved carry exit")
            evidence.add(phis[stored]["line"])
        expression = expr(update_value)
        evidence.add(carry["line"])
        if not isinstance(expression, Arithmetic) or expression.kind != "add":
            raise ValueError("Unsupported recurrence")
        term = expression.rhs if isinstance(expression.lhs, Accumulator) else expression.lhs
        if not (isinstance(expression.lhs, Accumulator) ^ isinstance(expression.rhs, Accumulator)):
            raise ValueError("Unresolved accumulation")
    else:
        expression = expr(stored)
        term = expression
    output_terms = polynomial(output)
    accesses.append(Access(buffer="out", kind="write", index=output, line=store["line"]))
    if len(axes) == 1 and contract.layout == "vector":
        it = axes[0]
        if len(graph["back_edges"]) != 1 or any(x not in {(), (it.name,)} for access in accesses for x in polynomial(access.index)):
            raise ValueError("Non-affine vector access")
        for access in accesses:
            access.stride = polynomial(access.index).get((it.name,), 0)
        reads = [polynomial(access.index) for access in accesses if access.kind == "read"]
        if any(x.get((it.name,)) != 1 or not -it.lower <= x.get((), 0) <= -it.upper_n_offset for x in reads):
            raise ValueError("Unbounded access")
        if output_terms not in ({}, {(it.name,): 1}):
            raise ValueError("Unrecognized footprint")
        if carry:
            if (it.lower, it.upper_n_offset) != (0, 0):
                raise ValueError("Unrecognized reduction bounds")
            operation = "prefix_sum" if output_terms else (
                "dot_product" if isinstance(term, Arithmetic) and term.kind == "multiply" and
                isinstance(term.lhs, Load) and isinstance(term.rhs, Load) and term.lhs.buffer != term.rhs.buffer else "reduction")
            reduction = [it.name]
        else:
            if not output_terms:
                raise ValueError("Scalar result without recurrence")
            operation = "stencil" if any(x.get((), 0) for x in reads) else "elementwise"
            reduction = []
    elif len(axes) == 3 and contract.layout == "matrix" and carry:
        if (len(graph["back_edges"]) != 3 or any((x.lower, x.upper_n_offset) != (0, 0) for x in axes)
                or not isinstance(term, Arithmetic) or term.kind != "multiply"
                or not isinstance(term.lhs, Load) or not isinstance(term.rhs, Load)):
            raise ValueError("Noncanonical matrix recurrence")
        i = next(key[1] for key, factor in output_terms.items() if len(key) == 2 and key[0] == "n" and factor == 1)
        j = next(key[0] for key, factor in output_terms.items() if len(key) == 1 and factor == 1)
        k = next(x.name for x in axes if x.name not in {i,j})
        by_buffer = {item.buffer: polynomial(item.index) for item in (term.lhs, term.rhs)}
        b_layouts = ({("n", k): 1, (j,): 1}, {("n", j): 1, (k,): 1})
        if (output_terms != {("n", i): 1, (j,): 1}
                or by_buffer.get("a") != {("n", i): 1, (k,): 1}
                or by_buffer.get("b") not in b_layouts):
            raise ValueError("Matrix access mismatch")
        # Attach semantic roles independent of the original outer-loop ordering.
        axes = [next(x for x in axes if x.name == name) for name in (i,j,k)]
        operation, reduction = "matrix_multiplication", [k]
    else:
        raise ValueError("Unsupported loop nesting")
    for access in accesses:
        terms = polynomial(access.index)
        for it in axes:
            unit = (it.name,)
            symbolic = tuple(sorted(("n", it.name)))
            constant = terms.get(unit, 0)
            scale = terms.get(symbolic, 0)
            stride = literal(constant)
            if scale:
                stride = expression_index("add", stride,
                                          expression_index("multiply", literal(scale), Index(kind="size")))
            access.strides[it.name] = stride
    return operation, Computation(expression=expression, iteration_domain=axes, output_index=output,
                                  reduction_axes=reduction, reduction_order="preserve" if reduction else "none",
                                  store_before_update=exclusive,
                                  accesses=accesses, evidence_lines=sorted(evidence),
                                  legality=["Disjoint ABI buffers", "No FP reassociation assumed", "Finite validation required"],
                                  unresolved=["Whole-program equivalence", "Microarchitectural locality and aliasing beyond the ABI"])
