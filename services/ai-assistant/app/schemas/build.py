"""Contract of POST /api/ai/builds (cahier des charges V3 §6.5). Money in integer cents, times in UTC."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Requirements(BaseModel):
    model_config = ConfigDict(extra='forbid')
    min_ram_gb: int | None = Field(default=None, ge=4, le=256, strict=True)
    min_storage_gb: int | None = Field(default=None, ge=64, le=16000, strict=True)
    warehouse_id: int | None = Field(default=None, gt=0, strict=True)


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    cpu_brand: Literal['AMD', 'Intel'] | None = None
    include_gpu: bool | None = None


class BuildRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    budget_cents: int = Field(ge=10_000, le=2_000_000, strict=True)
    usage: Literal['gaming', 'creation', 'office'] = 'gaming'
    requirements: Requirements = Field(default_factory=Requirements)
    preferences: Preferences = Field(default_factory=Preferences)


class BuildItem(BaseModel):
    category: str
    product_id: int
    sku: str
    name: str
    brand: str
    quantity: int
    unit_price_cents: int
    line_total_cents: int
    justification: str


class CompatibilityCheck(BaseModel):
    rule: str
    products: list[int]
    status: Literal['VALIDATED', 'UNKNOWN', 'FAILED']
    evidence: str
    proof: dict | None = None  # step 25: the Cypher query and parameters that prove this edge (replayable)


class Alternative(BaseModel):
    label: str
    total_cents: int
    warehouse_id: int
    performance_score: int
    cpu: str
    gpu: str | None


class BuildResponse(BaseModel):
    build_id: str
    status: Literal['BUILD', 'no_feasible_build']
    usage: str
    budget_cents: int
    total_cents: int | None
    remaining_cents: int | None
    warehouse_id: int | None
    warehouse: str | None
    performance_score: int | None
    fully_validated: bool
    items: list[BuildItem]
    compatibility_checks: list[CompatibilityCheck]
    price_checked_at: datetime
    stock_checked_at: datetime
    warnings: list[str]
    alternatives: list[Alternative]
    adjustments: list[str]
    solver: dict


class ChatRequest(BaseModel):
    """POST /api/ai/chat (step 22b). `context` carries the constraints of the previous turn."""
    model_config = ConfigDict(extra='forbid')
    message: str = Field(min_length=1, max_length=1000)
    context: dict | None = None


class ChatResponse(BaseModel):
    status: Literal['BUILD', 'no_feasible_build', 'needs_information', 'COMPATIBILITY']
    reply: str
    constraints: dict
    constraints_source: Literal['llm', 'rules']
    suggestions: dict
    suggestions_source: Literal['llm'] | None
    explanation_source: Literal['llm', 'template'] | None
    model: str
    llm_seconds: dict
    build: BuildResponse | None
    compatibility: 'CompatibilityAnswer | None' = None


class CompatibilityQuestion(BaseModel):
    """POST /api/ai/compatibility (step 25)."""
    model_config = ConfigDict(extra='forbid')
    product_a: int = Field(gt=0, strict=True)
    product_b: int = Field(gt=0, strict=True)


class CompatibilityAnswer(BaseModel):
    status: Literal['VALIDATED', 'NOT_PROVEN', 'NO_DIRECT_RULE', 'UNKNOWN_PRODUCT']
    answer: str
    rule: str | None
    products: list[dict]
    proof: dict | None


class ProofReplay(BaseModel):
    """POST /api/ai/proofs/verify: only the proof query itself is accepted."""
    model_config = ConfigDict(extra='forbid')
    cypher: str = Field(min_length=1, max_length=2000)
    parameters: dict
    expected_rows: list[dict]


class ProofVerdict(BaseModel):
    matches: bool
    rows: list[dict]
    expected_rows: list[dict]
    executed_at: str
    access_mode: Literal['READ']


ChatResponse.model_rebuild()
