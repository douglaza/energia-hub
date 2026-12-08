from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class DocumentType(str, Enum):
    contract = "contract"
    technical_report = "technical_report"
    service_order = "service_order"
    regulatory_opinion = "regulatory_opinion"
    customer_request = "customer_request"


class DocumentStatus(str, Enum):
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"


class WorkflowState(str, Enum):
    NEW = "NEW"
    PROCESSING = "PROCESSING"
    ANALYZED = "ANALYZED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    ARCHIVED = "ARCHIVED"
    REJECTED = "REJECTED"


class UserRole(str, Enum):
    admin = "admin"
    supervisor = "supervisor"
    analyst = "analyst"


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    document_type: DocumentType


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    document_type: DocumentType
    status: DocumentStatus
    workflow_state: WorkflowState
    original_filename: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class HumanReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approved: StrictBool
    comments: str | None = Field(default=None, max_length=4000)


class WorkflowTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_state: WorkflowState


class AnalysisStatus(str, Enum):
    processing = "processing"
    succeeded = "succeeded"
    failed = "failed"


class AnalysisResult(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )
    document_type: str = Field(min_length=1, max_length=80)
    supplier: str | None = Field(default=None, min_length=1, max_length=200)
    value: float | None = None
    risks: list[str] = Field(max_length=30)

    @field_validator("value", mode="before")
    @classmethod
    def require_json_number(cls, value: object) -> object:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ValueError("value must be a JSON number or null")
        return value


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    version: int
    status: AnalysisStatus
    source_sha256: str
    provider: str
    model: str | None
    extraction_method: str
    ocr_pages: list[int]
    result: AnalysisResult | None
    error_code: str | None
    error_message: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class MultiAgentStep(str, Enum):
    classifier = "classifier"
    extractor = "extractor"
    compliance = "compliance"
    reviewer = "reviewer"


class MultiAgentRunStatus(str, Enum):
    queued = "queued"
    running = "running"
    failed = "failed"
    succeeded = "succeeded"


class DocumentClassification(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    document_type: DocumentType
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=1, max_length=500)


class ExtractedEntities(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )
    supplier: str | None = Field(default=None, min_length=1, max_length=200)
    contract_value: float | None = None
    dates_or_periods: list[str] = Field(max_length=10)
    key_facts: list[str] = Field(max_length=10)

    @field_validator("contract_value", mode="before")
    @classmethod
    def require_json_number(cls, value: object) -> object:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ValueError("contract_value must be a JSON number or null")
        return value


class ComplianceFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    severity: Literal["low", "medium", "high"]
    concern: str = Field(min_length=1, max_length=600)
    evidence_excerpt: str | None = Field(default=None, max_length=400)
    suggested_check: str = Field(min_length=1, max_length=600)


class ComplianceAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    findings: list[ComplianceFinding] = Field(max_length=10)
    limitations: list[str] = Field(max_length=10)


class ReviewerChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    check: str = Field(min_length=1, max_length=400)
    reason: str = Field(min_length=1, max_length=500)


class HumanReviewerChecklist(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    items: list[ReviewerChecklistItem] = Field(min_length=1, max_length=15)


class MultiAgentOutputs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classification: DocumentClassification | None = None
    extraction: ExtractedEntities | None = None
    compliance: ComplianceAssessment | None = None
    reviewer_checklist: HumanReviewerChecklist | None = None


class MultiAgentWorkflowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=1, max_length=36)
    document_id: int
    source_sha256: str = Field(min_length=64, max_length=64)
    status: MultiAgentRunStatus
    current_step: MultiAgentStep | None
    completed_steps: list[MultiAgentStep]
    outputs: MultiAgentOutputs
    error_code: str | None
    created_at: datetime
    updated_at: datetime


class AssistantQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)


class AssistantQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=10000)
    tools_used: list[str] = Field(max_length=5)


class RagQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)


class RagSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: str = Field(min_length=2, max_length=8)
    document_id: int
    title: str = Field(min_length=1, max_length=200)
    page_number: int = Field(ge=1)
    excerpt: str = Field(min_length=1, max_length=1200)
    similarity: float = Field(ge=-1, le=1)


class RagQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=10000)
    sources: list[RagSource] = Field(max_length=10)


class RagIndexResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int
    chunks_indexed: int = Field(ge=1)
    source_sha256: str = Field(min_length=64, max_length=64)


class SearchDocumentsToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str | None = Field(default=None, min_length=1, max_length=200)
    document_type: DocumentType | None = None
    status: DocumentStatus | None = None
    workflow_state: WorkflowState | None = None
    limit: int = Field(default=10, ge=1, le=20, strict=True)


class SearchContractsToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str | None = Field(default=None, min_length=1, max_length=200)
    status: DocumentStatus | None = None
    workflow_state: WorkflowState | None = None
    limit: int = Field(default=10, ge=1, le=20, strict=True)


class GetPendingReviewsToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=10, ge=1, le=20, strict=True)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: str = Field(min_length=1)


class ReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    reviewer_user_id: int | None
    approved: bool
    reviewer: str
    comments: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    event_type: str
    actor_user_id: int | None
    actor_username: str | None
    target_type: str | None
    target_id: str | None
    details: dict | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
