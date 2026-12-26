from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class AgentCapability(str, Enum):
    READ_SIGNAL = "READ_SIGNAL"
    READ_MARKET_CONTEXT = "READ_MARKET_CONTEXT"
    READ_RESEARCH = "READ_RESEARCH"
    WRITE_ASSESSMENT = "WRITE_ASSESSMENT"


class AgentPolicy(BaseModel):
    """Explicit allowlist for agent capabilities.

    Execution and broker capabilities are intentionally absent from the enum.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed_capabilities: frozenset[AgentCapability] = Field(
        default_factory=lambda: frozenset({AgentCapability.READ_SIGNAL, AgentCapability.WRITE_ASSESSMENT})
    )

    def require(self, capability: AgentCapability) -> None:
        if capability not in self.allowed_capabilities:
            raise PermissionError(f"Agent capability is not permitted: {capability.value}")
