from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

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

class Proposal(Schema):
    source: str = Field(min_length=1, max_length=24000)
    strategy: str = Field(min_length=1, max_length=300)
    isa: list[Literal["avx2", "avx512f", "fma", "asimd"]] = Field(default_factory=list, max_length=4)
    assumptions: list[str] = Field(default_factory=list, max_length=10)

class Request(Schema):
    source: str = Field(min_length=1, max_length=24000)
    contract: Contract = Field(default_factory=Contract)
    mode: Literal["deterministic", "recorded", "live"] = "deterministic"
    budget: int = Field(3, ge=0, le=8)
    rounds: int = Field(3, ge=0, le=3)
    timeout: int = Field(8, ge=2, le=20)
    inference_budget: int = Field(5, ge=1, le=9)
    negative_control: bool = False
