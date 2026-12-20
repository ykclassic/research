from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SimulationTradeCreate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: UUID
    symbol: str = Field(min_length=3, max_length=32)
    side: Literal["LONG", "SHORT"]
    quantity: Decimal = Field(gt=0, max_digits=30, decimal_places=10)
    expected_entry_price: Decimal = Field(gt=0, max_digits=30, decimal_places=10)
    stop_loss: Decimal = Field(gt=0, max_digits=30, decimal_places=10)
    take_profit: Decimal = Field(gt=0, max_digits=30, decimal_places=10)
    idempotency_key: str = Field(min_length=16, max_length=128)

    @field_validator("quantity", "expected_entry_price", "stop_loss", "take_profit")
    @classmethod
    def finite_values(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError("Trade values must be finite positive amounts.")
        return value


class SimulationTradeClose(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    close_reason: Literal["MANUAL"] = "MANUAL"


class SimulationTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade_id: UUID
    account_id: UUID
    symbol: str
    quote_currency: str
    side: Literal["LONG", "SHORT"]
    quantity: Decimal
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    status: Literal["OPEN", "CLOSED"]
    exit_price: Decimal | None = None
    realized_pnl: Decimal | None = None
    quote_source: str
    quote_observed_at: datetime
    pricing_model: str
    opened_at: datetime
    closed_at: datetime | None = None
    close_reason: str | None = None
