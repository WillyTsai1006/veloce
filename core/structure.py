"""Bounded textual analysis of Clang's normalized single-function LLVM IR."""
import re

SSA = r"%[-\w.$]+"
LABEL = re.compile(r"^([-\w.$]+):$")
DEF = re.compile(rf"^({SSA}) = (.*)$")

def structure(ir):
    lines = ir.splitlines()
    if len(lines) > 2000 or sum(bool(LABEL.fullmatch(line)) for line in lines) > 192:
        return {"method": "single-function textual CFG/SSA analysis", "limit": "Structural analysis budget exceeded.",
                "blocks": {}, "edges": [], "back_edges": [], "definitions": {}, "uses": {},
                "phis": [], "loop_carried": [], "pointer_operations": [], "vector_widths": [],
                "reduction_candidates": [], "stride_candidates": []}
    blocks = {"entry": []}
    definitions, uses, edges, phis, memory = {}, {}, [], [], []
    inside = False
    block = "entry"
    for line_no, line in enumerate(lines, 1):
        if line.startswith("define "):
            if inside or any(blocks.values()):
                break
            inside = True
            continue
        if not inside:
            continue
        if line == "}":
            break
        label = LABEL.fullmatch(line)
        if label:
            block = label[1]
            blocks.setdefault(block, [])
            continue
        match = DEF.fullmatch(line)
        text = match[2] if match else line
        op = text.split(maxsplit=1)[0] if text else ""
        row = {"line": line_no, "block": block, "op": op, "ir": line}
        blocks[block].append(row)
        if match:
            definitions[match[1]] = row
        operands = re.sub(rf"label {SSA}", "", text)
        if op == "phi":
            incoming = re.findall(rf"\[\s*([^,]+),\s*({SSA})\s*\]", text)
            phis.append({**row, "result": match[1], "incoming": [
                {"value": v.strip(), "predecessor": predecessor[1:]} for v, predecessor in incoming]})
            operands = " ".join(v for v, _ in incoming)
        for value in set(re.findall(SSA, operands)):
            uses.setdefault(value, []).append(line_no)
        if op in {"br", "switch", "invoke", "indirectbr"}:
            for target in re.findall(rf"label ({SSA})", text):
                edges.append({"from": block, "to": target[1:], "line": line_no})
        if op in {"load", "store", "getelementptr"}:
            pointer = re.search(rf"\bptr ({SSA})", text)
            if pointer:
                memory.append({**row, "pointer": pointer[1],
                               "indices": re.findall(rf"\bi\d+ ({SSA}|-?\d+)", text) if op == "getelementptr" else []})
    blocks = {k: rows for k, rows in blocks.items() if rows}
    keys = set(blocks)
    incoming = {key: {e["from"] for e in edges if e["to"] == key and e["from"] in keys} for key in blocks}
    entry = next(iter(blocks), None)
    dom = {key: {key} if key == entry else keys.copy() for key in blocks}
    # Fixed point on the recognized CFG. Multiline terminators and exceptional LLVM are outside the subset.
    for _ in blocks:
        changed = False
        for key, parents in incoming.items():
            if key == entry:
                continue
            current = {key} | (set.intersection(*(dom[p] for p in parents)) if parents else set())
            changed |= dom[key] != current
            dom[key] = current
        if not changed:
            break
    back_edges = [e for e in edges if e["to"] in dom.get(e["from"], ()) and e["to"] in keys]
    carried = []
    for phi in phis:
        for incoming_value in phi["incoming"]:
            if any(e["to"] == phi["block"] and e["from"] == incoming_value["predecessor"] for e in back_edges):
                producer = definitions.get(incoming_value["value"])
                carried.append({"phi": phi["result"], "line": phi["line"], "incoming": incoming_value,
                                "producer_line": producer["line"] if producer else None,
                                "producer_opcode": producer["op"] if producer else None})
    for lines in uses.values():
        lines.sort()
    return {"method": "single-function textual CFG/SSA analysis", "blocks": {
                k: [r["line"] for r in v] for k, v in blocks.items()},
            "edges": edges, "back_edges": back_edges, "definitions": definitions,
            "uses": uses, "phis": phis, "loop_carried": carried, "pointer_operations": memory,
            "vector_widths": sorted({int(x) for x in re.findall(r"<(\d+) x ", ir)}),
            "reduction_candidates": [row for row in carried if row["producer_opcode"] in {"fadd", "fmul", "fsub"}],
            "stride_candidates": [{"phi": row["phi"], "line": row["producer_line"], "step": int(match[1])}
                                  for row in carried if row["producer_opcode"] in {"add", "sub"}
                                  if (match := re.search(r", (-?\d+)$", definitions[row["incoming"]["value"]]["ir"]))
                                  if row["producer_opcode"] == "add"]}
