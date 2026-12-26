from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.models.enhanced_signal import EnhancedSignalResponse
from app.models.signal import CryptoSignal, SignalQualificationStatus


class SignalDecisionStatus(str, Enum):
    NO_TRADE = "NO_TRADE"
    WAIT = "WAIT"
    QUALIFIED = "QUALIFIED"


class SignalDecision(BaseModel):
    """Canonical, fail-closed interpretation of existing engine output.

    This is signal qualification only. It is not a risk approval or execution
    authorization.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_id: str
    symbol: str
    status: SignalDecisionStatus
    signal_qualified: bool
    hard_gate_passed: bool | None = None
    quality_score: float | None = Field(default=None, ge=0, le=1)
    reasons: tuple[str, ...] = ()


def normalize_standard_signal(signal: CryptoSignal) -> SignalDecision:
    qualified = (
        signal.research_eligible
        and signal.qualification_status == SignalQualificationStatus.QUALIFIED
    )
    reasons = () if qualified else (signal.qualification_reasons or ("Standard signal qualification failed.",))
    return SignalDecision(
        signal_id=signal.signal_id,
        symbol=signal.symbol,
        status=SignalDecisionStatus.QUALIFIED if qualified else SignalDecisionStatus.NO_TRADE,
        signal_qualified=qualified,
        reasons=tuple(reasons),
    )


def normalize_enhanced_signal(response: EnhancedSignalResponse) -> SignalDecision:
    """Preserve the Enhanced engine's three-state decision without inference.

    EnhancedSignal currently uses CryptoSignal.qualification_status to reflect
    hard-gate passage, while checks.decision_status distinguishes WAIT from
    QUALIFIED. Therefore, the complete checks object is authoritative here.
    All three conditions below must agree before signal_qualified is true.
    """

    checks = response.checks
    decision_status = SignalDecisionStatus(checks.decision_status)
    qualified = (
        decision_status == SignalDecisionStatus.QUALIFIED
        and checks.hard_gate_passed
        and response.signal.research_eligible
        and response.signal.qualification_status == SignalQualificationStatus.QUALIFIED
    )
    if not checks.hard_gate_passed or decision_status == SignalDecisionStatus.NO_TRADE:
        status = SignalDecisionStatus.NO_TRADE
    elif decision_status == SignalDecisionStatus.WAIT:
        status = SignalDecisionStatus.WAIT
    elif qualified:
        status = SignalDecisionStatus.QUALIFIED
    else:
        status = SignalDecisionStatus.NO_TRADE

    reasons = tuple(dict.fromkeys((*checks.hard_gate_failures, *checks.quality_factor_failures)))
    if status == SignalDecisionStatus.NO_TRADE and not reasons:
        reasons = ("Enhanced signal did not satisfy its complete qualification contract.",)
    return SignalDecision(
        signal_id=response.signal.signal_id,
        symbol=response.signal.symbol,
        status=status,
        signal_qualified=qualified,
        hard_gate_passed=checks.hard_gate_passed,
        quality_score=checks.quality_score,
        reasons=reasons,
    )
