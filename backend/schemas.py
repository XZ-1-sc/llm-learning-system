from typing import Literal
from pydantic import BaseModel,Field
from datetime import datetime
from uuid import uuid4


class LearnerProfileCreate(BaseModel):
    python_level: Literal["beginner","intermediate","advanced"]
    ai_level: Literal["beginner","intermediate","advanced"]
    learning_goal: str = Field(min_length=1,max_length=200)
    weekly_hours: int = Field(ge=1,le=168)

class LearnerProfileRead(LearnerProfileCreate):
    id: int
    created_at: datetime

class DiagnosticSubmission(BaseModel):
    profile_id: int = Field(gt=0)
    answers: dict[str, Literal["A", "B", "C"]]


class DiagnosticResultRead(BaseModel):
    id: int
    profile_id: int
    score: int
    total: int
    incorrect_question_ids: list[str]
    created_at: datetime


LearningTopic = Literal["python", "llm", "rag"]


class LearningResourceRead(BaseModel):
    topic: LearningTopic
    title: str
    publisher: str
    source_url: str
    summary: str


class KnowledgePassageRead(BaseModel):
    id: str
    text: str
    source: LearningResourceRead


class RagQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")


class RagContextRequest(RagQuestion):
    search_query: str = Field(min_length=1, max_length=100, pattern=r"\S")


class RagCitation(BaseModel):
    passage_id: str
    source: LearningResourceRead


class RagContextRead(BaseModel):
    status: Literal["ready", "insufficient_evidence"]
    question: str
    context: str
    citations: list[RagCitation]


class RagAnswerRead(BaseModel):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[RagCitation]


class ModelUsageRead(BaseModel):
    model_calls: int
    unknown_calls: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None


class ModelUsageGroupRead(ModelUsageRead):
    model: str
    stage: Literal["verification", "generation"]


class RagTrace(BaseModel):
    trace_id: str = Field(default_factory=lambda: uuid4().hex)
    passage_id: str | None = None
    cosine_distance: float | None = None
    evidence_sufficient: bool | None = None
    model_calls: int = 0
    stage_ms: dict[str, float] = Field(default_factory=dict)
    total_ms: float = 0.0
    outcome: Literal["answered", "insufficient_evidence", "error"] = "error"
    failed_stage: str | None = None


class RagTraceRead(RagTrace):
    created_at: datetime


class VerifiedRagAnswerRead(RagAnswerRead):
    evidence_quote: str | None = None
    trace: RagTrace


class LearningPlanStep(BaseModel):
    task: str
    estimated_minutes: int
    resources: list[LearningResourceRead]


class LearningPlanRead(BaseModel):
    diagnostic_id: int
    profile_id: int
    learning_goal: str
    weekly_hours: int
    steps: list[LearningPlanStep]
