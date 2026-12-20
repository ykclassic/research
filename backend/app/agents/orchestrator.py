from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from pydantic import ValidationError

from app.agents.context import SignalAnalysisContext
from app.agents.contracts import AgentAssessment, AgentRunResult, AgentRunStatus
from app.agents.policies import AgentCapability, AgentPolicy
from app.agents.registry import AgentRegistration, AgentRegistry


class AgentOrchestrator:
    """Run specialist assessments with bounded concurrency and timeouts.

    Agent failures are returned as typed statuses. They never change the
    deterministic signal decision or create an execution permission.
    """

    def __init__(self, registry: AgentRegistry, *, max_concurrency: int = 4) -> None:
        if not 1 <= max_concurrency <= 32:
            raise ValueError("max_concurrency must be between 1 and 32")
        self._registry = registry
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def _run_one(
        self,
        registration: AgentRegistration,
        context: SignalAnalysisContext,
    ) -> AgentRunResult:
        policy = AgentPolicy(allowed_capabilities=registration.capabilities)
        try:
            policy.require(AgentCapability.READ_SIGNAL)
            policy.require(AgentCapability.WRITE_ASSESSMENT)
        except PermissionError:
            return AgentRunResult(
                agent_id=registration.agent_id,
                status=AgentRunStatus.FAILED,
                error_code="AGENT_CAPABILITY_MISSING",
            )

        # CryptoSignal is frozen at the top level but contains dictionaries.
        # Give every agent its own deep copy to prevent cross-agent mutation.
        agent_context = context.model_copy(deep=True)
        async with self._semaphore:
            try:
                raw = await asyncio.wait_for(
                    registration.agent.assess(agent_context),
                    timeout=registration.timeout_seconds,
                )
            except TimeoutError:
                return AgentRunResult(
                    agent_id=registration.agent_id,
                    status=AgentRunStatus.TIMED_OUT,
                    error_code="AGENT_TIMEOUT",
                )
            except Exception:
                return AgentRunResult(
                    agent_id=registration.agent_id,
                    status=AgentRunStatus.FAILED,
                    error_code="AGENT_FAILED",
                )

        try:
            assessment = raw if isinstance(raw, AgentAssessment) else AgentAssessment.model_validate(raw)
        except (ValidationError, TypeError, ValueError):
            return AgentRunResult(
                agent_id=registration.agent_id,
                status=AgentRunStatus.INVALID_RESULT,
                error_code="AGENT_RESULT_INVALID",
            )

        now = datetime.now(timezone.utc)
        if (
            assessment.agent_id != registration.agent_id
            or assessment.signal_id != context.signal.signal_id
            or assessment.symbol != context.signal.symbol
            or assessment.agent_version != registration.version
            or assessment.observed_at < context.created_at
            or assessment.observed_at > now
            or assessment.expires_at > context.expires_at
            or assessment.expires_at <= now
        ):
            return AgentRunResult(
                agent_id=registration.agent_id,
                status=AgentRunStatus.INVALID_RESULT,
                error_code="AGENT_CONTEXT_MISMATCH_OR_EXPIRED",
            )

        return AgentRunResult(
            agent_id=registration.agent_id,
            status=AgentRunStatus.COMPLETED,
            assessment=assessment,
        )

    async def run(self, context: SignalAnalysisContext) -> tuple[AgentRunResult, ...]:
        registrations = self._registry.registrations()
        if not registrations:
            return ()
        results = await asyncio.gather(
            *(self._run_one(registration, context) for registration in registrations)
        )
        return tuple(results)
