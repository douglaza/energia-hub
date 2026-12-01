from datetime import datetime, timezone
from enum import Enum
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
    original_filename: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class HumanReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approved: StrictBool
    reviewer: str = Field(min_length=1, max_length=120)
    comments: str | None = Field(default=None, max_length=4000)


class ReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    approved: bool
    reviewer: str
    comments: str | None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
