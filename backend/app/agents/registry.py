from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from app.agents.context import SignalAnalysisContext
from app.agents.contracts import AgentAssessment
from app.agents.policies import AgentCapability


class SpecialistAgent(Protocol):
    async def assess(self, context: SignalAnalysisContext) -> AgentAssessment:
        """Return an assessment bound to the supplied signal context."""


@dataclass(frozen=True)
class AgentRegistration:
    agent_id: str
    version: str
    agent: SpecialistAgent
    capabilities: frozenset[AgentCapability]
    timeout_seconds: float


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, AgentRegistration] = {}

    def register(
        self,
        *,
        agent_id: str,
        version: str,
        agent: SpecialistAgent,
        capabilities: frozenset[AgentCapability] | None = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", agent_id):
            raise ValueError("Agent ID must be a lowercase identifier of 2–64 characters")
        if agent_id in self._agents:
            raise ValueError(f"Agent is already registered: {agent_id}")
        if not version.strip():
            raise ValueError("Agent version is required")
        if not 0.05 <= timeout_seconds <= 60:
            raise ValueError("Agent timeout must be between 0.05 and 60 seconds")
        if not callable(getattr(agent, "assess", None)):
            raise TypeError("Registered agent must implement async assess(context)")
        allowed = capabilities if capabilities is not None else frozenset({
            AgentCapability.READ_SIGNAL,
            AgentCapability.WRITE_ASSESSMENT,
        })
        self._agents[agent_id] = AgentRegistration(
            agent_id=agent_id,
            version=version,
            agent=agent,
            capabilities=frozenset(allowed),
            timeout_seconds=timeout_seconds,
        )

    def registrations(self) -> tuple[AgentRegistration, ...]:
        return tuple(self._agents[key] for key in sorted(self._agents))

    def get(self, agent_id: str) -> AgentRegistration:
        return self._agents[agent_id]

    def __len__(self) -> int:
        return len(self._agents)
