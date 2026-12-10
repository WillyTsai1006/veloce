from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, model_validator

Operation = Literal["elementwise", "reduction", "dot_product", "matrix_multiplication", "stencil", "prefix_sum", "unknown"]

class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Contract(Schema):
    language: Literal["c", "cpp"] = "cpp"
    layout: Literal["vector", "matrix"] = "vector"
    mode: Literal["strict", "relaxed"] = "strict"
    atol: float = Field(1e-6, ge=0, le=1)
    rtol: float = Field(1e-5, ge=0, le=1)

class Hypothesis(Schema):
    operation: Operation
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(max_length=12)

class Tensor(Schema):
    name: str
    dtype: Literal["float32"]
    shape: list[Literal["n", "1"]]

class SemanticIR(Schema):
    schema_version: Literal["1.0"] = "1.0"
    operation: Operation
    hypotheses: list[Hypothesis] = Field(max_length=8)
    inputs: list[Tensor]
    output: Tensor
    memory_pattern: str
    dependencies: list[str]
    constraints: Contract
    side_effects: str
    optimization_opportunities: list[str]
    unknowns: list[str]

class Index(Schema):
    kind: Literal["constant", "axis", "size", "add", "multiply"]
    value: int | None = None
    axis: str | None = Field(default=None, pattern=r"^x[0-9]+$")
    operands: list["Index"] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def check_shape(self):
        if (self.value is not None) != (self.kind == "constant") or (self.axis is not None) != (self.kind == "axis"):
            raise ValueError("Index payload does not match its kind")
        if len(self.operands) != (2 if self.kind in {"add", "multiply"} else 0):
            raise ValueError("Invalid index arity")
        return self

class Load(Schema):
    kind: Literal["load"] = "load"
    buffer: Literal["a", "b"]
    index: Index

class Constant(Schema):
    kind: Literal["constant"] = "constant"
    hexadecimal_f32: str = Field(pattern=r"^-?0x[0-9a-f]+\.[0-9a-f]+p[+-][0-9]+$")

class Accumulator(Schema):
    kind: Literal["accumulator"] = "accumulator"

class Arithmetic(Schema):
    kind: Literal["add", "subtract", "multiply", "divide"]
    lhs: "Expression"
    rhs: "Expression"

Expression = Annotated[Union[Load, Constant, Accumulator, Arithmetic], Field(discriminator="kind")]
Arithmetic.model_rebuild()

class Axis(Schema):
    name: str = Field(pattern=r"^x[0-9]+$")
    lower: int
    upper_n_offset: int
    step: Literal[1] = 1
    phi_line: int
    guard_line: int

class Access(Schema):
    buffer: Literal["a", "b", "out"]
    kind: Literal["read", "write"]
    index: Index
    stride: int | None = None
    strides: dict[str, Index] = Field(default_factory=dict)
    line: int

class Computation(Schema):
    expression: Expression
    iteration_domain: list[Axis]
    output_index: Index
    reduction_axes: list[str]
    reduction_order: Literal["none", "preserve"]
    store_before_update: bool = False
    accesses: list[Access]
    evidence_lines: list[int]
    legality: list[str]
    unresolved: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_domain(self):
        names = {axis.name for axis in self.iteration_domain}
        if not names or len(names) != len(self.iteration_domain) or not set(self.reduction_axes) <= names:
            raise ValueError("Invalid computation domain")
        if bool(self.reduction_axes) != (self.reduction_order == "preserve"):
            raise ValueError("Reduction order does not match its axes")
        return self

class SemanticIRV2(SemanticIR):
    schema_version: Literal["2.0"] = "2.0"
    computation: Computation | None = None
    structural_method: str = "Conservative scalar LLVM subset"


class TypedHypothesis(Schema):
    operation: Operation
    contract: Contract
    computation: Computation | None
    unresolved: list[str] = Field(max_length=24)


class Proposal(Schema):
    source: str = Field(min_length=1, max_length=48000)
    parameters: dict[str, int | str] = Field(default_factory=dict)
    strategy: str = Field(min_length=1, max_length=300)
    isa: list[Literal["avx2", "avx512f", "fma", "asimd"]] = Field(default_factory=list, max_length=4)
    assumptions: list[str] = Field(default_factory=list, max_length=10)

class Request(Schema):
    source: str = Field(min_length=1, max_length=24000)
    contract: Contract = Field(default_factory=Contract)
    mode: Literal["deterministic", "recorded", "live", "hybrid"] = "deterministic"
    budget: int = Field(3, ge=0, le=8)
    rounds: int = Field(3, ge=0, le=3)
    timeout: int = Field(8, ge=2, le=20)
    inference_budget: int = Field(5, ge=1, le=9)
    negative_control: bool = False
    selection: Literal["global", "adaptive"] = "global"
