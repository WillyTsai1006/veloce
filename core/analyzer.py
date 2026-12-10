from collections import Counter
from hashlib import sha256
import json
import re

from core.structure import structure

def language_flags(contract):
    return ["-x", "c", "-std=c17"] if contract.language == "c" else ["-x", "c++", "-std=c++20"]

def analyze(tool, source, contract):
    (tool.work / "original.src").write_text(source)
    check_signature(tool, "/work/original.src", contract)
    base = [*language_flags(contract), "-O2", "-ffp-contract=off", "-fno-discard-value-names",
            "-Rpass=loop-vectorize", "-Rpass-missed=loop-vectorize", "-Rpass-analysis=loop-vectorize"]
    remarks = tool.compile([*base, "-S", "-emit-llvm", "/work/original.src", "-o", "/work/original.ll"])
    tool.compile([*base, "-S", "/work/original.src", "-o", "/work/original.s"])
    ir = (tool.work / "original.ll").read_text()
    asm = (tool.work / "original.s").read_text()
    clean = anonymize(ir)
    tool.compile([*language_flags(contract), "-O1", "-fno-vectorize", "-fno-slp-vectorize",
                  "-fno-unroll-loops", "-ffp-contract=off", "-fno-discard-value-names",
                  "-S", "-emit-llvm", "/work/original.src", "-o", "/work/structural.ll"])
    scalar = (tool.work / "structural.ll").read_text()
    kernel = re.search(r"^define [^\n]* @kernel\([^\n]*\n.*?^}", scalar, re.M | re.S)
    canonical = anonymize(kernel[0]) if kernel else ""
    opcodes = Counter(re.findall(r"^\s*(?:%\w+\s*=\s*)?(load|store|phi|br|getelementptr|ret|call|fadd|fmul|fsub|fdiv|select|icmp)\b", clean, re.M))
    return {"llvm_ir": ir, "assembly": asm, "anonymized_ir": clean,
            "ir_sha256": sha256(clean.encode()).hexdigest(), "remarks": remarks,
            "structural_ir": canonical, "structure": {**structure(canonical), "optimized_vectors": [
                {"line": i, "widths": sorted({int(x) for x in re.findall(r"<(\d+) x ", line)})}
                for i, line in enumerate(clean.splitlines(), 1) if re.search(r"<\d+ x ", line)]},
            "features": {"method": "text heuristics", "instruction_histogram": dict(opcodes),
                         "phi_nodes": opcodes["phi"], "branch_instructions": opcodes["br"],
                         "vector_types": sorted(set(re.findall(r"<\d+ x (?:float|i\d+)>", clean))),
                         "address_calculations": opcodes["getelementptr"],
                         "reduction_hint": bool(opcodes["phi"] and (opcodes["fadd"] or opcodes["fmul"])),
                         "indexed_memory_hint": bool(opcodes["getelementptr"] and opcodes["load"])}}

def check_signature(tool, source, contract, flags=()):
    ast, _ = tool.inspect([*language_flags(contract), *flags, "-Xclang", "-ast-dump=json",
                           "-Xclang", "-ast-dump-filter=kernel", "-fsyntax-only", source])
    data = ast.decode().strip()
    decoder = json.JSONDecoder()
    while data:
        decl, length = decoder.raw_decode(data)
        data = data[length:].lstrip()
        if decl.get("kind") != "FunctionDecl" or decl.get("mangledName") != "kernel":
            continue
        inner = decl.get("inner", [])
        types = [item["type"].get("desugaredQualType", item["type"]["qualType"]).replace(" ", "")
                 for item in inner if item["kind"] == "ParmVarDecl"]
        if (types == ["constfloat*", "constfloat*", "float*", "int"]
                and re.fullmatch(r"void \([^()]*\)(?: noexcept)?", decl.get("type", {}).get("qualType", ""))
                and decl.get("storageClass") != "static"
                and not decl.get("variadic")
                and any(item["kind"] == "CompoundStmt" for item in inner)):
            return
    raise ValueError('Define void kernel(const float *a, const float *b, float *out, int n). Use extern "C" in C++.')

def anonymize(ir):
    symbols = {}
    def substitute(value):
        if value.startswith("@llvm."):
            return value
        if value not in symbols:
            symbols[value] = value[0] + "s" + str(len(symbols))
        return symbols[value]
    lines = []
    for line in ir.splitlines():
        if line.startswith((";", "source_filename", "!", "module asm")):
            continue
        line = line.split(";", 1)[0].strip()
        line = re.sub(r",?\s*![-\w.]+\s+!\d+", "", line)
        line = re.sub(r'^([\w.$-]+):', lambda m: substitute("%" + m[1])[1:] + ":", line)
        line = re.sub(r'[%@](?:"[^"]+"|[-\w.$]+)', lambda m: substitute(m[0]), line)
        # Constant strings and debug-like payloads carry no numeric kernel evidence.
        line = re.sub(r'c"[^"]*"', 'c"<redacted>"', line)
        if line:
            lines.append(line)
    return "\n".join(lines)
