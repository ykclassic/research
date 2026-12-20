from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

import jwt

from fastapi import APIRouter, Cookie, Depends, HTTPException

from app.api.auth import SESSION_COOKIE, UserResponse, _require_csrf, get_current_user
from app.config import settings
from app.models.execution import (
    ExecutionApprovalChallengeRequest,
    ExecutionApprovalDecisionRequest,
    ExecutionRequest,
    ExecutionResult,
    SimulationAccount,
    SimulationAccountCreate,
)
from app.services.entitlement import FeatureNotEntitledError, require_feature
from app.services.execution_persistence import (
    get_execution_intent_approval_preview,
    record_execution_approval,
    register_execution_approval_challenge,
    create_simulation_account,
    list_simulation_accounts,
)
from app.services.supabase_data import DataConflictError, DataServiceError

router = APIRouter(prefix="/api/execution", tags=["execution"])

EXECUTION_FEATURE = "live_trade_execution"
SIMULATION_FEATURE = "paper_trade_simulation"


def _require_execution_entitlement(user: UserResponse, access_token: str | None) -> None:
    """Require the current Premium feature grant for every approval mutation."""
    if not access_token:
        raise HTTPException(status_code=401, detail="Authentication required.")
    try:
        entitlement = require_feature(access_token, user.id, EXECUTION_FEATURE)
    except FeatureNotEntitledError as exc:
        raise HTTPException(
            status_code=403,
            detail="Live execution is not available for this account.",
        ) from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Execution authorization could not be verified.",
        ) from exc
    if (
        entitlement.get("plan_id") != "premium"
        or not isinstance(entitlement.get("features"), dict)
        or entitlement["features"].get(EXECUTION_FEATURE) is not True
    ):
        raise HTTPException(
            status_code=403,
            detail="Live execution is available only on the Premium plan.",
        )




def _require_simulation_entitlement(user: UserResponse, access_token: str | None) -> None:
    """Simulation uses a distinct server-side grant; it never implies live access."""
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


@router.get("/simulation/accounts", response_model=list[SimulationAccount])
async def get_simulation_accounts(
    user: Annotated[UserResponse, Depends(get_current_user)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> list[SimulationAccount]:
    _require_simulation_entitlement(user, access_token)
    try:
        return [SimulationAccount.model_validate(row) for row in list_simulation_accounts(user_id=UUID(user.id))]
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Simulation accounts could not be loaded.",
        ) from exc


@router.post(
    "/simulation/accounts",
    response_model=SimulationAccount,
    status_code=201,
)
async def post_simulation_account(
    payload: SimulationAccountCreate,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> SimulationAccount:
    """Create a virtual account only from an explicit user-entered starting balance."""
    _require_simulation_entitlement(user, access_token)
    try:
        receipt = create_simulation_account(
            user_id=UUID(user.id),
            currency=payload.currency,
            initial_equity=format(payload.initial_equity, "f"),
        )
        return SimulationAccount.model_validate({
            "account_id": str(receipt.account_id),
            "currency": receipt.currency,
            "initial_equity": receipt.initial_equity,
            "cash_balance": receipt.cash_balance,
            "current_equity": receipt.current_equity,
            "account_version": receipt.account_version,
            "status": receipt.status,
            "created_at": receipt.created_at,
            "updated_at": receipt.updated_at,
        })
    except DataConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail="A simulation account with this currency already exists with different initialization details.",
        ) from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Simulation account storage is temporarily unavailable.",
        ) from exc

@router.post("/order", response_model=ExecutionResult)
async def submit_execution(
    payload: ExecutionRequest,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> ExecutionResult:
    """Fail closed until server-side approval persistence and revalidation exist.

    Client-supplied approval assertions are not accepted as authorization.
    This boundary authenticates the caller, validates CSRF, and checks the
    current server-side entitlement, but intentionally never calls an adapter.
    """
    del payload  # The public request is not actionable until the contract is complete.

    if not access_token:
        raise HTTPException(status_code=401, detail="Authentication required.")

    try:
        entitlement = require_feature(access_token, user.id, EXECUTION_FEATURE)
        if (
            entitlement.get("plan_id") != "premium"
            or not isinstance(entitlement.get("features"), dict)
            or entitlement["features"].get(EXECUTION_FEATURE) is not True
        ):
            raise HTTPException(
                status_code=403,
                detail="Live execution is available only on the Premium plan.",
            )
    except FeatureNotEntitledError as exc:
        raise HTTPException(
            status_code=403,
            detail="Live execution is not available for this account.",
        ) from exc
    except DataServiceError as exc:
        # Never leak provider/database details. Any entitlement lookup failure
        # must deny the request rather than permit a fallback.
        raise HTTPException(
            status_code=503,
            detail="Execution authorization could not be verified.",
        ) from exc

    # Premium entitlement alone is not sufficient. No persisted approval ledger,
    # snapshot revalidation, idempotency barrier, or live execution gate exists.
    raise HTTPException(
        status_code=503,
        detail="Execution is disabled until trusted revalidation and execution orchestration are separately reviewed.",
    )


@router.get("/intents/{intent_id}/approval-preview")
async def get_approval_preview(
    intent_id: UUID,
    user: Annotated[UserResponse, Depends(get_current_user)],
) -> dict:
    """Return exact stored proposal fields for the authenticated owner to review."""
    try:
        return get_execution_intent_approval_preview(
            user_id=UUID(user.id),
            intent_id=intent_id,
        )
    except DataServiceError as exc:
        # Includes foreign, expired, missing, and already-decided intents.
        raise HTTPException(
            status_code=404,
            detail="Execution intent is unavailable for approval.",
        ) from exc


@router.post("/intents/{intent_id}/approval-challenge")
async def create_approval_challenge(
    intent_id: UUID,
    payload: ExecutionApprovalChallengeRequest,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> dict[str, str]:
    """Issue a short-lived token bound to this user, intent, hash, and action."""
    _require_execution_entitlement(user, access_token)
    user_id = UUID(user.id)
    try:
        preview = get_execution_intent_approval_preview(
            user_id=user_id,
            intent_id=intent_id,
        )
        if preview["request_hash"] != payload.request_hash:
            raise HTTPException(
                status_code=409,
                detail="The proposal changed. Reload the approval preview before deciding.",
            )
        now = datetime.now(timezone.utc)
        intent_expires_at = datetime.fromisoformat(
            str(preview["expires_at"]).replace("Z", "+00:00")
        )
        challenge_expires_at = min(now + timedelta(minutes=5), intent_expires_at)
        if challenge_expires_at <= now:
            raise HTTPException(status_code=409, detail="The intent has expired.")
        challenge_jti = secrets.token_urlsafe(24)
        register_execution_approval_challenge(
            user_id=user_id,
            intent_id=intent_id,
            request_hash=preview["request_hash"],
            decision=payload.decision,
            challenge_jti=challenge_jti,
            expires_at=challenge_expires_at,
        )
        token = jwt.encode(
            {
                "aud": "execution-approval",
                "sub": str(user_id),
                "intent_id": str(intent_id),
                "request_hash": preview["request_hash"],
                "decision": payload.decision,
                "jti": challenge_jti,
                "iat": now,
                "exp": challenge_expires_at,
            },
            hashlib.sha256(("execution-approval:" + settings.csrf_secret).encode("utf-8")).digest(),
            algorithm="HS256",
        )
        return {"challenge": token, "expires_at": challenge_expires_at.isoformat()}
    except HTTPException:
        raise
    except DataServiceError as exc:
        raise HTTPException(
            status_code=404,
            detail="Execution intent is unavailable for approval.",
        ) from exc


@router.post("/intents/{intent_id}/approval")
async def decide_execution_approval(
    intent_id: UUID,
    payload: ExecutionApprovalDecisionRequest,
    user: Annotated[UserResponse, Depends(get_current_user)],
    _: Annotated[None, Depends(_require_csrf)],
    access_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> dict[str, str]:
    """Persist a CSRF-protected decision bound to the currently stored intent.

    The actor is always derived from the verified session. The caller cannot
    submit an actor UUID or an approval snapshot. Execution remains disabled.
    """
    _require_execution_entitlement(user, access_token)
    user_id = UUID(user.id)
    try:
        claims = jwt.decode(
            payload.challenge,
            hashlib.sha256(("execution-approval:" + settings.csrf_secret).encode("utf-8")).digest(),
            algorithms=["HS256"],
            audience="execution-approval",
            options={"require": ["exp", "iat", "sub", "aud", "intent_id", "request_hash", "decision", "jti"]},
        )
        if (
            claims.get("sub") != str(user_id)
            or claims.get("intent_id") != str(intent_id)
            or claims.get("request_hash") != payload.request_hash
            or claims.get("decision") != payload.decision
        ):
            raise HTTPException(status_code=403, detail="Approval challenge does not match this decision.")
        preview = get_execution_intent_approval_preview(
            user_id=user_id,
            intent_id=intent_id,
        )
        if preview["request_hash"] != payload.request_hash:
            raise HTTPException(
                status_code=409,
                detail="The proposal changed. Reload the approval preview before deciding.",
            )

        approval_snapshot = {
            "intent_id": str(intent_id),
            "request_hash": preview["request_hash"],
            "account_ref": preview["account_ref"],
            "symbol": preview["symbol"],
            "side": preview["side"],
            "quantity": preview["quantity"],
            "entry_price": preview["entry_price"],
            "stop_loss": preview["stop_loss"],
            "take_profit": preview["take_profit"],
            "risk_policy_version": preview["risk_policy_version"],
        }
        expiry_value = str(preview["expires_at"])
        intent_expires_at = datetime.fromisoformat(
            expiry_value.replace("Z", "+00:00")
        )
        receipt = record_execution_approval(
            user_id=user_id,
            intent_id=intent_id,
            decision=payload.decision,
            actor_user_id=user_id,
            approval_snapshot=approval_snapshot,
            challenge_jti=str(claims["jti"]),
            expires_at=intent_expires_at,
        )
        return {"approval_id": str(receipt.approval_id), "decision": payload.decision}
    except HTTPException:
        raise
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=403, detail="Approval challenge is invalid or expired.") from exc
    except DataServiceError as exc:
        raise HTTPException(
            status_code=409,
            detail="The intent could not be approved; it may be expired or already decided.",
        ) from exc
