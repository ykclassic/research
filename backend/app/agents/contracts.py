from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


def _require_aware(value: datetime, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


class AgentDisposition(str, Enum):
    SUPPORT = "SUPPORT"
    OPPOSE = "OPPOSE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class AgentRunStatus(str, Enum):
    COMPLETED = "COMPLETED"
    TIMED_OUT = "TIMED_OUT"
    FAILED = "FAILED"
    INVALID_RESULT = "INVALID_RESULT"


class AgentEvidence(BaseModel):
    """A concise, attributable item of evidence supplied to an agent assessment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str = Field(min_length=1, max_length=256)
    source_type: str = Field(min_length=1, max_length=64)
    observed_at: datetime
    summary: str = Field(min_length=1, max_length=1200)
    uri: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def validate_timestamp(self) -> "AgentEvidence":
        _require_aware(self.observed_at, "Evidence observed_at")
        return self


class AgentAssessment(BaseModel):
    """Agent opinion bound to one immutable signal identity.

    This model deliberately has no order, position-size, execution-mode or
    authorization fields. Agent opinions are evidence, not trade permissions.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: str = Field(default_factory=lambda: str(uuid4()), min_length=1)
    agent_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    agent_version: str = Field(min_length=1, max_length=64)
    signal_id: str = Field(min_length=1, max_length=128)
    symbol: str = Field(min_length=1, max_length=64)
    disposition: AgentDisposition
    confidence: float = Field(ge=0, le=1)
    observed_at: datetime
    expires_at: datetime
    rationale: str = Field(min_length=1, max_length=3000)
    evidence: tuple[AgentEvidence, ...] = ()
    contradictions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_lifetime(self) -> "AgentAssessment":
        _require_aware(self.observed_at, "Assessment observed_at")
        _require_aware(self.expires_at, "Assessment expires_at")
        if self.expires_at <= self.observed_at:
            raise ValueError("Agent assessment expiry must follow its observation time")
        if any(not item.strip() for item in self.contradictions):
            raise ValueError("Agent contradictions must not contain empty entries")
        return self


class AgentRunResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    status: AgentRunStatus
    assessment: AgentAssessment | None = None
    error_code: str | None = None

    @model_validator(mode="after")
    def validate_result_shape(self) -> "AgentRunResult":
        if self.status == AgentRunStatus.COMPLETED and self.assessment is None:
            raise ValueError("Completed agent runs require an assessment")
        if self.status != AgentRunStatus.COMPLETED and self.assessment is not None:
            raise ValueError("Non-completed agent runs cannot contain an assessment")
        if self.status == AgentRunStatus.COMPLETED and self.error_code is not None:
            raise ValueError("Completed agent runs cannot contain an error code")
        return self
