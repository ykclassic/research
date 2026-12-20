from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.agents.context import SignalAnalysisContext
from app.agents.contracts import AgentAssessment, AgentDisposition, AgentRunStatus
from app.agents.decision import (
    SignalDecision,
    SignalDecisionStatus,
    normalize_enhanced_signal,
    normalize_standard_signal,
)
from app.agents.orchestrator import AgentOrchestrator
from app.agents.policies import AgentCapability, AgentPolicy
from app.agents.registry import AgentRegistry
from app.models.enhanced_signal import EnhancedSignalChecks
from app.models.signal import CryptoSignal, RiskRewardStatus, SignalDirection, SignalQualificationStatus


def make_signal(**updates) -> CryptoSignal:
    now = datetime.now(timezone.utc)
    values = {
        "symbol": "BTC/USDT",
        "signal": SignalDirection.BUY,
        "score": 0.7,
        "confidence": 0.7,
        "confluence": 0.7,
        "price": 100.0,
        "entry_price": 100.0,
        "stop_loss": 98.0,
        "take_profit": 104.0,
        "calculated_at": now,
        "latest_candle_timestamp": now,
        "source": "test",
        "components": (),
        "research_eligible": True,
        "minimum_confidence": 0.5,
        "minimum_risk_reward": 2.0,
        "qualification_status": SignalQualificationStatus.QUALIFIED,
        "risk_reward_status": RiskRewardStatus.AVAILABLE,
    }
    values.update(updates)
    return CryptoSignal(**values)


def make_context(signal: CryptoSignal | None = None) -> SignalAnalysisContext:
    now = datetime.now(timezone.utc)
    signal = signal or make_signal()
    decision = SignalDecision(
        signal_id=signal.signal_id,
        symbol=signal.symbol,
        status=SignalDecisionStatus.QUALIFIED,
        signal_qualified=True,
    )
    return SignalAnalysisContext(
        signal=signal,
        decision=decision,
        engine_kind="standard",
        created_at=now,
        expires_at=now + timedelta(minutes=1),
    )


def test_standard_signal_rejection_is_fail_closed():
    signal = make_signal(
        research_eligible=False,
        qualification_status=SignalQualificationStatus.REJECTED,
        qualification_reasons=("RR below threshold",),
    )
    decision = normalize_standard_signal(signal)
    assert decision.status == SignalDecisionStatus.NO_TRADE
    assert not decision.signal_qualified
    assert decision.reasons == ("RR below threshold",)


def test_standard_signal_requires_both_qualification_fields():
    signal = make_signal(research_eligible=True, qualification_status=SignalQualificationStatus.REJECTED)
    decision = normalize_standard_signal(signal)
    assert decision.status == SignalDecisionStatus.NO_TRADE


def test_enhanced_wait_is_not_promoted_by_signal_hard_gate_status():
    signal = make_signal(
        research_eligible=False,
        qualification_status=SignalQualificationStatus.QUALIFIED,
        qualification_reasons=("displacement_confirmed",),
    )
    checks = EnhancedSignalChecks(
        htf_bias="BULLISH",
        htf_aligned=True,
        setup_structure_aligned=True,
        valid_poi=True,
        premium_discount_valid=True,
        liquidity_sweep_confirmed=False,
        displacement_confirmed=False,
        micro_structure_confirmed=False,
        entry_location_valid=True,
        structural_stop_valid=True,
        opposing_liquidity_target=True,
        path_to_target_clear=True,
        minimum_rr_met=True,
        session_valid=True,
        volatility_valid=True,
        news_filter_passed=True,
        hard_gate_passed=True,
        quality_score=1.0,
        decision_status="WAIT",
        quality_factor_failures=("liquidity_sweep_confirmed",),
        next_confirmation="Wait for sweep",
    )
    response = SimpleNamespace(signal=signal, checks=checks)
    decision = normalize_enhanced_signal(response)
    assert decision.status == SignalDecisionStatus.WAIT
    assert not decision.signal_qualified
    assert decision.hard_gate_passed is True


def test_enhanced_hard_gate_failure_remains_no_trade_at_perfect_quality():
    signal = make_signal(research_eligible=False, qualification_status=SignalQualificationStatus.REJECTED)
    checks = EnhancedSignalChecks(
        htf_bias="BULLISH",
        htf_aligned=True,
        setup_structure_aligned=True,
        valid_poi=True,
        premium_discount_valid=True,
        liquidity_sweep_confirmed=True,
        displacement_confirmed=True,
        micro_structure_confirmed=True,
        entry_location_valid=True,
        structural_stop_valid=True,
        opposing_liquidity_target=True,
        path_to_target_clear=False,
        minimum_rr_met=True,
        session_valid=True,
        volatility_valid=True,
        news_filter_passed=True,
        hard_gate_passed=False,
        quality_score=1.0,
        decision_status="NO_TRADE",
        hard_gate_failures=("path_to_target_clear",),
        next_confirmation="Resolve path",
    )
    decision = normalize_enhanced_signal(SimpleNamespace(signal=signal, checks=checks))
    assert decision.status == SignalDecisionStatus.NO_TRADE
    assert not decision.signal_qualified
    assert decision.reasons == ("path_to_target_clear",)


def test_agent_assessment_requires_valid_expiry():
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        AgentAssessment(
            agent_id="signal_reader",
            agent_version="v1",
            signal_id="s1",
            symbol="BTC/USDT",
            disposition=AgentDisposition.SUPPORT,
            confidence=0.8,
            observed_at=now,
            expires_at=now,
            rationale="Evidence supports the existing signal.",
        )


def test_agent_policy_does_not_expose_execution_capability():
    assert "EXECUTE_ORDER" not in {capability.value for capability in AgentCapability}
    policy = AgentPolicy()
    with pytest.raises(PermissionError):
        policy.require(AgentCapability.READ_RESEARCH)


class SuccessfulAgent:
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        now = datetime.now(timezone.utc)
        return AgentAssessment(
            agent_id="signal_reader",
            agent_version="v1",
            signal_id=context.signal.signal_id,
            symbol=context.signal.symbol,
            disposition=AgentDisposition.SUPPORT,
            confidence=0.8,
            observed_at=now,
            expires_at=context.expires_at,
            rationale="The existing signal evidence is internally consistent.",
        )


class TimeoutAgent:
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        import asyncio

        await asyncio.sleep(0.2)
        raise AssertionError("unreachable")


class MismatchedAgent:
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        now = datetime.now(timezone.utc)
        return AgentAssessment(
            agent_id="mismatched",
            agent_version="v1",
            signal_id=context.signal.signal_id,
            symbol=context.signal.symbol,
            disposition=AgentDisposition.SUPPORT,
            confidence=0.8,
            observed_at=now,
            expires_at=context.expires_at,
            rationale="Wrong agent identity.",
        )


class MutatingAgent:
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        context.signal.structural_conditions["injected"] = True
        now = datetime.now(timezone.utc)
        return AgentAssessment(
            agent_id="mutator",
            agent_version="v1",
            signal_id=context.signal.signal_id,
            symbol=context.signal.symbol,
            disposition=AgentDisposition.SUPPORT,
            confidence=0.5,
            observed_at=now,
            expires_at=context.expires_at,
            rationale="Mutation attempt is isolated to this agent's context copy.",
        )


class EmptyCapabilityAgent:
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        raise AssertionError("Agent must not run without required declared capabilities")


@pytest.mark.asyncio
async def test_orchestrator_returns_valid_assessment():
    registry = AgentRegistry()
    registry.register(agent_id="signal_reader", version="v1", agent=SuccessfulAgent())
    results = await AgentOrchestrator(registry).run(make_context())
    assert len(results) == 1
    assert results[0].status == AgentRunStatus.COMPLETED


@pytest.mark.asyncio
async def test_orchestrator_isolates_agent_timeout():
    registry = AgentRegistry()
    registry.register(agent_id="slow_agent", version="v1", agent=TimeoutAgent(), timeout_seconds=0.05)
    results = await AgentOrchestrator(registry).run(make_context())
    assert results[0].status == AgentRunStatus.TIMED_OUT
    assert results[0].error_code == "AGENT_TIMEOUT"


@pytest.mark.asyncio
async def test_orchestrator_rejects_agent_identity_mismatch():
    registry = AgentRegistry()
    registry.register(agent_id="signal_reader", version="v1", agent=MismatchedAgent())
    results = await AgentOrchestrator(registry).run(make_context())
    assert results[0].status == AgentRunStatus.INVALID_RESULT


@pytest.mark.asyncio
async def test_orchestrator_does_not_share_mutable_signal_dictionaries():
    context = make_context(make_signal(structural_conditions={"baseline": "present"}))
    registry = AgentRegistry()
    registry.register(agent_id="mutator", version="v1", agent=MutatingAgent())
    results = await AgentOrchestrator(registry).run(context)
    assert results[0].status == AgentRunStatus.COMPLETED
    assert "injected" not in context.signal.structural_conditions


@pytest.mark.asyncio
async def test_orchestrator_rejects_missing_required_capabilities():
    registry = AgentRegistry()
    registry.register(
        agent_id="no_capability",
        version="v1",
        agent=EmptyCapabilityAgent(),
        capabilities=frozenset(),
    )
    results = await AgentOrchestrator(registry).run(make_context())
    assert results[0].status == AgentRunStatus.FAILED
    assert results[0].error_code == "AGENT_CAPABILITY_MISSING"


def test_registry_rejects_duplicate_agent_ids():
    registry = AgentRegistry()
    registry.register(agent_id="signal_reader", version="v1", agent=SuccessfulAgent())
    with pytest.raises(ValueError):
        registry.register(agent_id="signal_reader", version="v2", agent=SuccessfulAgent())
