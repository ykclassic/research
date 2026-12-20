from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agents.decision import SignalDecision
from app.models.signal import CryptoSignal


class SignalAnalysisContext(BaseModel):
    """Immutable, request-scoped context shared by specialist agents."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    analysis_id: str = Field(default_factory=lambda: str(uuid4()))
    user_id: str | None = None
    signal: CryptoSignal
    decision: SignalDecision
    engine_kind: str = Field(pattern=r"^(standard|enhanced)$")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    market_snapshot_id: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def validate_context(self) -> "SignalAnalysisContext":
        if self.expires_at <= self.created_at:
            raise ValueError("Analysis context expiry must follow creation time")
        if self.decision.signal_id != self.signal.signal_id:
            raise ValueError("Decision signal_id does not match signal")
        if self.decision.symbol != self.signal.symbol:
            raise ValueError("Decision symbol does not match signal")
        return self
