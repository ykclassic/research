from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.risk import PositionQualification
from app.models.strategy import SignalDirection


class ExecutionMode(str, Enum):
    RESEARCH_ONLY = "RESEARCH_ONLY"
    PAPER = "PAPER"
    LIVE = "LIVE"


class OrderStatus(str, Enum):
    REJECTED = "REJECTED"
    ACCEPTED = "ACCEPTED"
    FILLED = "FILLED"
    FAILED = "FAILED"


class ExecutionAuthorization(BaseModel):
    model_config = ConfigDict(frozen=True)

    approved: bool = False
    approval_id: str | None = None
    approved_at: datetime | None = None
    expires_at: datetime | None = None


class OrderRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    client_order_id: str = Field(min_length=1)
    experiment_id: str | None = None
    symbol: str = Field(min_length=1)
    direction: SignalDirection
    quantity: float = Field(gt=0)
    entry_price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    take_profit: float = Field(gt=0)
    strategy_id: str = Field(min_length=1)
    risk_policy_version: str = Field(min_length=1)
    execution_mode: ExecutionMode
    created_at: datetime


class ExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    client_order_id: str
    broker_order_id: str | None = None
    symbol: str
    direction: SignalDirection
    status: OrderStatus
    execution_mode: ExecutionMode
    requested_quantity: float
    filled_quantity: float = Field(default=0, ge=0)
    requested_entry_price: float
    fill_price: float | None = None
    stop_loss: float
    take_profit: float
    strategy_id: str
    experiment_id: str | None = None
    generated_at: datetime
    executed_at: datetime | None = None
    message: str


class ExecutionRequest(BaseModel):
    """Public request shape intentionally excludes client-authored approval data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    position: PositionQualification
    execution_mode: ExecutionMode = ExecutionMode.PAPER
    client_order_id: str | None = None
    experiment_id: str | None = None


class ExecutionApprovalChallengeRequest(BaseModel):
    """The requested action and hash; identity and challenge are server-derived."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: Literal["APPROVE", "REJECT"]
    request_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExecutionApprovalDecisionRequest(ExecutionApprovalChallengeRequest):
    """A one-time signed challenge is required to persist a decision."""

    challenge: str = Field(min_length=32, max_length=4096)


from decimal import Decimal
from pydantic import field_validator


class SimulationAccountCreate(BaseModel):
    """Explicit virtual starting capital; never inferred from portfolio holdings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    initial_equity: Decimal = Field(gt=0, max_digits=30, decimal_places=10)

    @field_validator("initial_equity")
    @classmethod
    def finite_initial_equity(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError("Initial simulation equity must be a finite positive amount.")
        return value


class SimulationAccount(BaseModel):
    model_config = ConfigDict(frozen=True)

    account_id: str
    currency: str
    initial_equity: Decimal
    cash_balance: Decimal
    current_equity: Decimal
    account_version: int = Field(ge=1)
    status: str
    created_at: datetime
    updated_at: datetime
