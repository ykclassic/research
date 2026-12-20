from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.services.supabase_data import DataRequestError, service_request

PRICING_MODEL = "provider_reference_no_fee_v1"


def _rpc(name: str, payload: dict[str, Any]) -> Any:
    response = service_request("POST", f"rpc/{name}", json=payload)
    try:
        return response.json()
    except ValueError as exc:
        raise DataRequestError("Simulation trade persistence returned an invalid response.") from exc


def _decimal(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise DataRequestError("Simulation trade persistence returned an invalid amount.") from exc
    if not result.is_finite():
        raise DataRequestError("Simulation trade persistence returned a non-finite amount.")
    return result


def _trade(row: dict[str, Any]) -> dict[str, Any]:
    required = {
        "account_id", "symbol", "quote_currency", "side", "quantity", "entry_price", "stop_loss",
        "take_profit", "status", "quote_source", "quote_observed_at",
        "pricing_model", "opened_at",
    }
    if (
        not isinstance(row, dict)
        or not required.issubset(row)
        or not (row.get("trade_id") or row.get("id"))
    ):
        raise DataRequestError("Simulation trade response is incomplete.")
    try:
        return {
            "trade_id": str(row.get("trade_id") or row["id"]),
            "account_id": str(row["account_id"]),
            "symbol": str(row["symbol"]),
            "quote_currency": str(row["quote_currency"]),
            "side": str(row["side"]),
            "quantity": _decimal(row["quantity"]),
            "entry_price": _decimal(row["entry_price"]),
            "stop_loss": _decimal(row["stop_loss"]),
            "take_profit": _decimal(row["take_profit"]),
            "status": str(row["status"]),
            "exit_price": _decimal(row["exit_price"]) if row.get("exit_price") is not None else None,
            "realized_pnl": _decimal(row["realized_pnl"]) if row.get("realized_pnl") is not None else None,
            "quote_source": str(row["quote_source"]),
            "quote_observed_at": row["quote_observed_at"],
            "pricing_model": str(row["pricing_model"]),
            "opened_at": row["opened_at"],
            "closed_at": row.get("closed_at"),
            "close_reason": row.get("close_reason"),
        }
    except (TypeError, ValueError, KeyError) as exc:
        raise DataRequestError("Simulation trade response is invalid.") from exc


def open_trade(
    *,
    user_id: UUID,
    account_id: UUID,
    idempotency_key: str,
    symbol: str,
    quote_currency: str,
    side: str,
    quantity: Decimal,
    entry_price: Decimal,
    expected_entry_price: Decimal,
    stop_loss: Decimal,
    take_profit: Decimal,
    quote_source: str,
    quote_observed_at: datetime,
) -> dict[str, Any]:
    rows = _rpc(
        "open_simulation_trade",
        {
            "p_user_id": str(user_id),
            "p_account_id": str(account_id),
            "p_idempotency_key": idempotency_key,
            "p_symbol": symbol,
            "p_quote_currency": quote_currency,
            "p_side": side,
            "p_quantity": format(quantity, "f"),
            "p_entry_price": format(entry_price, "f"),
            "p_expected_entry_price": format(expected_entry_price, "f"),
            "p_stop_loss": format(stop_loss, "f"),
            "p_take_profit": format(take_profit, "f"),
            "p_quote_source": quote_source,
            "p_quote_observed_at": quote_observed_at.isoformat(),
            "p_pricing_model": PRICING_MODEL,
        },
    )
    if not isinstance(rows, list) or len(rows) != 1:
        raise DataRequestError("Simulation trade was not persisted.")
    return _trade(rows[0])


def list_trades(*, user_id: UUID, account_id: UUID | None = None) -> list[dict[str, Any]]:
    rows = _rpc(
        "list_simulation_trades",
        {"p_user_id": str(user_id), "p_account_id": str(account_id) if account_id else None},
    )
    if not isinstance(rows, list):
        raise DataRequestError("Simulation trades could not be loaded.")
    return [_trade(row) for row in rows]


def close_trade(
    *,
    user_id: UUID,
    trade_id: UUID,
    exit_price: Decimal,
    quote_source: str,
    quote_observed_at: datetime,
    close_reason: str = "MANUAL",
) -> dict[str, Any]:
    rows = _rpc(
        "close_simulation_trade",
        {
            "p_user_id": str(user_id),
            "p_trade_id": str(trade_id),
            "p_exit_price": format(exit_price, "f"),
            "p_quote_source": quote_source,
            "p_quote_observed_at": quote_observed_at.isoformat(),
            "p_close_reason": close_reason,
        },
    )
    if not isinstance(rows, list) or len(rows) != 1:
        raise DataRequestError("Simulation trade could not be closed.")
    row = rows[0]
    return {
        "trade_id": str(row["trade_id"]),
        "account_id": str(row["account_id"]),
        "status": str(row["status"]),
        "entry_price": _decimal(row["entry_price"]),
        "exit_price": _decimal(row["exit_price"]),
        "quantity": _decimal(row["quantity"]),
        "side": str(row["side"]),
        "realized_pnl": _decimal(row["realized_pnl"]),
        "closed_at": row["closed_at"],
    }
