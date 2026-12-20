from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query

from app.api.auth import SESSION_COOKIE, UserResponse, _require_csrf, get_current_user
from app.models import FreshnessStatus, QuoteStatus
from app.models.simulation_trading import SimulationTrade, SimulationTradeClose, SimulationTradeCreate
from app.services.entitlement import FeatureNotEntitledError, require_feature
from app.services.quote_service import QuoteService
from app.services.simulation_trading import close_trade, list_trades, open_trade
from app.services.supabase_data import DataConflictError, DataRequestError, DataServiceError, DataUnavailableError
from app.symbols import normalize_symbol

router = APIRouter(prefix="/api/execution/simulation", tags=["paper-trading"])
quote_service = QuoteService()
SIMULATION_FEATURE = "paper_trade_simulation"
MAX_QUOTE_AGE_SECONDS = 15
MAX_APPROVED_ENTRY_DRIFT_PCT = Decimal('0.05')


def _require_simulation_access(user: UserResponse, access_token: str | None) -> None:
    if not access_token:
        raise HTTPException(status_code=401, detail="Authentication required.")
    try:
        require_feature(access_token, user.id, SIMULATION_FEATURE)
    except FeatureNotEntitledError as exc:
        raise HTTPException(
            status_code=403,
            detail="Paper-trade simulation is not enabled for this account.",
        ) from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Simulation authorization could not be verified.",
        ) from exc


async def _fresh_reference_quote(symbol: str):
    try:
        quote = await quote_service.get_quote(symbol, force_refresh=True)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="A current provider reference price is unavailable.",
        ) from exc

    if (
        quote.status != QuoteStatus.LIVE
        or quote.freshness_status != FreshnessStatus.FRESH
        or quote.price is None
        or quote.price <= 0
    ):
        raise HTTPException(
            status_code=503,
            detail="A fresh LIVE provider quote is required for paper execution.",
        )
    observed_at = quote.provider_timestamp or quote.timestamp
    if observed_at is None or observed_at.tzinfo is None or observed_at.utcoffset() is None:
        raise HTTPException(
            status_code=503,
            detail="The provider quote has no valid observation timestamp.",
        )
    observed_at = observed_at.astimezone(timezone.utc)
    age = (datetime.now(timezone.utc) - observed_at).total_seconds()
    if age < -2 or age > MAX_QUOTE_AGE_SECONDS:
        raise HTTPException(
            status_code=409,
            detail="The provider quote is stale or has an invalid future timestamp. Refresh and try again.",
        )
    if not quote.source:
        raise HTTPException(
            status_code=503,
            detail="The provider quote has no verifiable source.",
        )
    return Decimal(str(quote.price)), quote.source, observed_at


@router.get("/trades", response_model=list[SimulationTrade])
async def get_paper_trades(
    user: Annotated[UserResponse, Depends(get_current_user)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    account_id: UUID | None = Query(default=None),
) -> list[SimulationTrade]:
    _require_simulation_access(user, access_token)
    try:
        rows = list_trades(user_id=UUID(user.id), account_id=account_id)
        return [SimulationTrade.model_validate(row) for row in rows]
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Paper trades could not be loaded.",
        ) from exc


@router.post("/trades", response_model=SimulationTrade, status_code=201)
async def create_paper_trade(
    payload: SimulationTradeCreate,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> SimulationTrade:
    _require_simulation_access(user, access_token)
    try:
        symbol = normalize_symbol(payload.symbol).internal
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="The requested market symbol is not supported.") from exc

    entry_price, source, observed_at = await _fresh_reference_quote(symbol)
    entry_drift_pct = abs(entry_price / payload.expected_entry_price - Decimal("1")) * Decimal("100")
    if entry_drift_pct > MAX_APPROVED_ENTRY_DRIFT_PCT:
        raise HTTPException(
            status_code=409,
            detail="The provider price moved more than 0.05% from the price you reviewed. Review the updated price before confirming.",
        )
    try:
        row = open_trade(
            user_id=UUID(user.id),
            account_id=payload.account_id,
            idempotency_key=payload.idempotency_key,
            symbol=symbol,
            side=payload.side,
            quantity=payload.quantity,
            entry_price=entry_price,
            stop_loss=payload.stop_loss,
            take_profit=payload.take_profit,
            quote_source=source,
            quote_observed_at=observed_at,
        )
        return SimulationTrade.model_validate(row)
    except DataConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail="The idempotency key conflicts with a different paper trade.",
        ) from exc
    except DataRequestError as exc:
        raise HTTPException(
            status_code=422,
            detail="Paper trade failed a server-side validation or risk check.",
        ) from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Paper trade persistence is temporarily unavailable.",
        ) from exc


@router.post("/trades/{trade_id}/close")
async def close_paper_trade(
    trade_id: UUID,
    payload: SimulationTradeClose,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> dict:
    _require_simulation_access(user, access_token)
    try:
        owned = next(
            (row for row in list_trades(user_id=UUID(user.id)) if row["trade_id"] == str(trade_id)),
            None,
        )
    except DataServiceError as exc:
        raise HTTPException(status_code=503, detail="Paper trade could not be loaded.") from exc
    if owned is None or owned["status"] != "OPEN":
        raise HTTPException(status_code=404, detail="Open paper trade was not found.")

    exit_price, source, observed_at = await _fresh_reference_quote(owned["symbol"])
    try:
        return close_trade(
            user_id=UUID(user.id),
            trade_id=trade_id,
            exit_price=exit_price,
            quote_source=source,
            quote_observed_at=observed_at,
            close_reason=payload.close_reason,
        )
    except DataUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail="Paper trade persistence is temporarily unavailable.",
        ) from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=409,
            detail="Paper trade could not be closed; it may already be closed or unavailable.",
        ) from exc
