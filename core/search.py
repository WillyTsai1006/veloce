"""Typed deterministic code generation. Candidate sources remain subject to native validation."""
from core.lift import polynomial
from core.schema import Accumulator, Arithmetic, Constant, Load, Proposal
from examples.dataset import source_code

SYMBOLS = {"add": "+", "subtract": "-", "multiply": "*", "divide": "/"}

def index_c(expr, axes=None):
    if expr.kind == "constant":
        return str(expr.value)
    if expr.kind == "axis":
        return (axes or {}).get(expr.axis, expr.axis)
    if expr.kind == "size":
        return "n"
    left, right = (index_c(x, axes) for x in expr.operands)
    return f"({left}{'+' if expr.kind == 'add' else '*'}{right})"

def expression_c(expr, loads=None, accumulator="sum"):
    if isinstance(expr, Constant):
        return expr.hexadecimal_f32 + "f"
    if isinstance(expr, Accumulator):
        return accumulator
    if isinstance(expr, Load):
        key = (expr.buffer, tuple(sorted(polynomial(expr.index).items())))
        return (loads or {}).get(key, f"{expr.buffer}[{index_c(expr.index)}]")
    return f"({expression_c(expr.lhs, loads, accumulator)}{SYMBOLS[expr.kind]}{expression_c(expr.rhs, loads, accumulator)})"

def proposal(body, contract, strategy, **parameters):
    return Proposal(source=source_code(body, contract.language), strategy=strategy, parameters=parameters,
                    assumptions=["Generated from typed scalar LLVM recovery", "Disjoint buffers", "Differential validation required"])

def matrix_variants(model, contract, vector_width, cache_size):
    row, col, reduction = [x.name for x in model.iteration_domain]
    term = model.expression
    product = term.rhs if isinstance(term.lhs, Accumulator) else term.lhs
    b_access = product.rhs if product.rhs.buffer == "b" else product.lhs
    b_lane = index_c(b_access.index, {col: f"({col}+lane)"})
    first_is_a = product.lhs.buffer == "a"
    accumulator_first = isinstance(term.lhs, Accumulator)
    def update(left, right):
        product = f"({left}*{right})" if first_is_a else f"({right}*{left})"
        return f"sum+{product}" if accumulator_first else f"{product}+sum"
    for width in dict.fromkeys((min(vector_width, 8), 4, 2)):
        if width < 2:
            continue
        body = f"""for(int {row}=0;{row}<n;++{row}) {{
  int {col}=0;
  for(; {col}+{width-1}<n; {col}+={width}) {{
    float acc[{width}] = {{0}};
    for(int {reduction}=0; {reduction}<n; ++{reduction}) {{
      const float left=a[{row}*n+{reduction}];
      #pragma clang loop unroll(full)
      for(int lane=0; lane<{width}; ++lane) {{
        const float right=b[{b_lane}];
        const float sum=acc[lane];
        acc[lane]={update('left','right')};
      }}
    }}
    for(int lane=0; lane<{width}; ++lane) out[{row}*n+{col}+lane]=acc[lane];
  }}
  for(;{col}<n;++{col}) {{
    float sum=0.0f;
    for(int {reduction}=0;{reduction}<n;++{reduction}) sum={expression_c(model.expression)};
    out[{row}*n+{col}]=sum;
  }}
}}"""
        yield proposal(body, contract, f"Ordered matrix microtile, {width} adjacent columns", width=width, tail="scalar", family="microtile")
        if width == min(vector_width, 8) and cache_size:
            tile = 64 if cache_size >= 32 else 16
            tile_body = f"""for(int {row}=0;{row}<n;++{row}) {{
  for(int {col}=0;{col}<n;++{col}) out[{row}*n+{col}]=0.f;
  for(int start=0;start<n;start+={tile}) {{
    int end=start+{tile}<n?start+{tile}:n;
    for(int {reduction}=0;{reduction}<n;++{reduction}) {{
      for(int {col}=start;{col}<end;++{col}) {{
        const float sum=out[{row}*n+{col}];
        out[{row}*n+{col}]={expression_c(model.expression)};
      }}
    }}
  }}
}}"""
            yield proposal(tile_body, contract, f"Cache-oriented row scan, {tile} columns", tile=tile, family="row-tile")

def generate(semantic, hardware, sizes):
    model = semantic.computation
    if model is None:
        return
    contract = semantic.constraints
    flags = hardware["cpu"]["isa"]
    vector_width = 8 if "avx2" in flags else 4 if "asimd" in flags or "sse2" in flags else 1
    l1 = next((x["size"] for x in hardware["cpu"]["cache"] if x["type"] == "Data" and x["level"] == "1"), "")
    cache = int(l1[:-1]) if l1.endswith("K") and l1[:-1].isdigit() else 0
    if semantic.operation == "matrix_multiplication":
        yield from matrix_variants(model, contract, vector_width, cache)
        return
    iteration = model.iteration_domain[0]
    name = iteration.name
    end = f"n+({iteration.upper_n_offset})"
    expr = expression_c(model.expression)
    store = f"out[{index_c(model.output_index)}]"
    loop = f"for(int {name}={iteration.lower};{name}<{end};++{name})"
    if semantic.operation in {"reduction", "dot_product"} and contract.mode == "relaxed":
        recurrence = model.expression
        term = recurrence.rhs if isinstance(recurrence.lhs, Accumulator) else recurrence.lhs
        if all(x > 4 for x in sizes):
            pieces = expression_c(term)
            body = f"""float lanes[4]={{0}};
{loop} lanes[{name}&3]+={pieces};
out[0]=((lanes[0]+lanes[1])+lanes[2])+lanes[3];"""
            yield proposal(body, contract, "Relaxed four-lane sum with deterministic fold", family="multi-accumulator", lanes=4)
    if semantic.operation == "stencil":
        reads = {(p.buffer, tuple(sorted(polynomial(p.index).items()))) for p in model.accesses if p.kind == "read"}
        expected = {("a", tuple(sorted({(name,): 1, **({(): offset} if offset else {})}.items())))
                    for offset in (-1, 0, 1)}
        if reads == expected and (iteration.lower, iteration.upper_n_offset) == (1,-1):
            replacements = {key: {-1: "left", 0: "center", 1: "right"}[dict(key[1]).get((), 0)] for key in reads}
            body = f"""if(n<=2) return;
float left=a[0], center=a[1];
{loop} {{
  const float right=a[{name}+1];
  {store}={expression_c(model.expression, replacements)};
  left=center; center=right;
}}"""
            yield proposal(body, contract, "Three-point register sliding window", family="sliding-window", radius=1)
    for unroll in (2,4,8):
        if all(size < unroll for size in sizes):
            continue
        if model.reduction_axes:
            inner = f"sum={expr};"
            if semantic.operation == "prefix_sum":
                inner = f"{store}=sum; {inner}" if model.store_before_update else f"{inner} {store}=sum;"
            body = f"float sum=0.0f;\n#pragma clang loop unroll_count({unroll})\n{loop} {{ {inner} }}"
            if semantic.operation != "prefix_sum":
                body += "\nout[0]=sum;"
            yield proposal(body, contract, f"Ordered accumulation, unroll {unroll}", family="ordered-unroll", unroll=unroll)
        else:
            lanes = max(1, vector_width//2) if unroll == 4 else vector_width
            body = (f"#pragma clang loop vectorize_width({lanes}) interleave_count({unroll//2})\n"
                    f"{loop} {store}={expr};")
            yield proposal(body, contract, f"Indexed expression, vector width hint {lanes}", family="vector-hint",
                           lanes=lanes, interleave=unroll//2, tail="compiler")
