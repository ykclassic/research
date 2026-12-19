from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from app.services.supabase_data import DataRequestError, service_request


ApprovalDecision = Literal["APPROVE", "REJECT"]
ExecutionResultStatus = Literal["FILLED", "FAILED", "REJECTED", "UNKNOWN"]


@dataclass(frozen=True)
class IntentReceipt:
    intent_id: UUID
    created: bool


@dataclass(frozen=True)
class ExecutionApprovalReceipt:
    approval_id: UUID


@dataclass(frozen=True)
class ExecutionRecordReceipt:
    execution_record_id: UUID


def _rpc(name: str, payload: dict[str, Any]) -> Any:
    """Invoke a transactional execution persistence RPC using server credentials.

    Callers must authenticate the user and enforce entitlement before invoking
    these functions. This module deliberately has no exchange adapter and never
    submits orders.
    """
    response = service_request("POST", f"rpc/{name}", json=payload)
    try:
        return response.json()
    except ValueError as exc:
        raise DataRequestError("Execution persistence returned an invalid response.") from exc


def create_execution_intent(
    *,
    user_id: UUID,
    idempotency_key: str,
    request_hash: str | None = None,
    signal_snapshot: dict[str, Any],
    account_snapshot: dict[str, Any],
    market_snapshot: dict[str, Any],
    risk_snapshot: dict[str, Any],
    expires_at: datetime,
) -> IntentReceipt:
    canonical_request_hash = _rpc(
        "execution_intent_request_sha256",
        {
            "p_signal_snapshot": signal_snapshot,
            "p_account_snapshot": account_snapshot,
            "p_market_snapshot": market_snapshot,
            "p_risk_snapshot": risk_snapshot,
        },
    )
    if not isinstance(canonical_request_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", canonical_request_hash):
        raise DataRequestError("Canonical execution request hash could not be verified.")
    if request_hash is not None and request_hash != canonical_request_hash:
        raise DataRequestError("Request hash does not match canonical execution snapshots.")

    rows = _rpc(
        "create_execution_intent",
        {
            "p_user_id": str(user_id),
            "p_idempotency_key": idempotency_key,
            "p_request_hash": canonical_request_hash,
            "p_signal_snapshot": signal_snapshot,
            "p_account_snapshot": account_snapshot,
            "p_market_snapshot": market_snapshot,
            "p_risk_snapshot": risk_snapshot,
            "p_expires_at": expires_at.isoformat(),
        },
    )
    if not isinstance(rows, list) or not rows or not rows[0].get("intent_id"):
        raise DataRequestError("Execution intent was not persisted.")
    row = rows[0]
    return IntentReceipt(intent_id=UUID(row["intent_id"]), created=bool(row["created"]))


def register_execution_approval_challenge(
    *,
    user_id: UUID,
    intent_id: UUID,
    request_hash: str,
    decision: ApprovalDecision,
    challenge_jti: str,
    expires_at: datetime,
) -> None:
    """Persist a challenge nonce before returning the signed challenge to a client."""
    challenge_jti_hash = hashlib.sha256(challenge_jti.encode("utf-8")).hexdigest()
    registered = _rpc(
        "register_execution_approval_challenge",
        {
            "p_user_id": str(user_id),
            "p_intent_id": str(intent_id),
            "p_request_hash": request_hash,
            "p_decision": decision,
            "p_challenge_jti_hash": challenge_jti_hash,
            "p_expires_at": expires_at.isoformat(),
        },
    )
    if registered is not True:
        raise DataRequestError("Approval challenge could not be persisted.")


def record_execution_approval(
    *,
    user_id: UUID,
    intent_id: UUID,
    decision: ApprovalDecision,
    actor_user_id: UUID,
    approval_snapshot: dict[str, Any],
    challenge_jti: str,
    snapshot_hash: str | None = None,
    expires_at: datetime,
) -> ExecutionApprovalReceipt:
    canonical_snapshot_hash = _rpc(
        "execution_snapshot_sha256",
        {"p_snapshot": approval_snapshot},
    )
    if not isinstance(canonical_snapshot_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", canonical_snapshot_hash):
        raise DataRequestError("Canonical approval snapshot hash could not be verified.")
    if snapshot_hash is not None and snapshot_hash != canonical_snapshot_hash:
        raise DataRequestError("Approval snapshot hash does not match its canonical content.")

    approval_id = _rpc(
        "record_execution_approval",
        {
            "p_user_id": str(user_id),
            "p_intent_id": str(intent_id),
            "p_decision": decision,
            "p_actor_user_id": str(actor_user_id),
            "p_approval_snapshot": approval_snapshot,
            "p_snapshot_hash": canonical_snapshot_hash,
            "p_expires_at": expires_at.isoformat(),
            "p_challenge_jti_hash": hashlib.sha256(challenge_jti.encode("utf-8")).hexdigest(),
        },
    )
    if not isinstance(approval_id, str):
        raise DataRequestError("Execution approval was not persisted.")
    return ExecutionApprovalReceipt(approval_id=UUID(approval_id))


def claim_execution(
    *,
    user_id: UUID,
    intent_id: UUID,
    approval_id: UUID,
    revalidation_snapshot: dict[str, Any],
    revalidation_hash: str,
) -> None:
    claimed = _rpc(
        "claim_execution",
        {
            "p_user_id": str(user_id),
            "p_intent_id": str(intent_id),
            "p_approval_id": str(approval_id),
            "p_revalidation_snapshot": revalidation_snapshot,
            "p_revalidation_hash": revalidation_hash,
        },
    )
    if claimed is not True:
        raise DataRequestError("Execution claim could not be confirmed.")


def record_execution_result(
    *,
    user_id: UUID,
    intent_id: UUID,
    approval_id: UUID,
    idempotency_key: str,
    result_status: ExecutionResultStatus,
    broker_order_id: str | None,
    result_snapshot: dict[str, Any],
) -> ExecutionRecordReceipt:
    record_id = _rpc(
        "record_execution_result",
        {
            "p_user_id": str(user_id),
            "p_intent_id": str(intent_id),
            "p_approval_id": str(approval_id),
            "p_idempotency_key": idempotency_key,
            "p_result_status": result_status,
            "p_broker_order_id": broker_order_id,
            "p_result_snapshot": result_snapshot,
        },
    )
    if not isinstance(record_id, str):
        raise DataRequestError("Execution result was not persisted.")
    return ExecutionRecordReceipt(execution_record_id=UUID(record_id))


def get_execution_intent_approval_preview(*, user_id: UUID, intent_id: UUID) -> dict[str, Any]:
    """Load the immutable, owner-scoped proposal fields for explicit approval.

    The database RPC enforces ownership and only returns intents that are still
    awaiting approval and unexpired. Callers must derive user_id from a verified
    authenticated session; never accept it from request JSON.
    """
    preview = _rpc(
        "get_execution_intent_approval_preview",
        {"p_user_id": str(user_id), "p_intent_id": str(intent_id)},
    )
    if not isinstance(preview, dict):
        raise DataRequestError("Execution intent preview could not be verified.")
    required = {
        "intent_id", "request_hash", "account_ref", "symbol", "side", "quantity",
        "entry_price", "stop_loss", "take_profit", "risk_policy_version", "expires_at",
    }
    if not required.issubset(preview) or not re.fullmatch(
        r"[a-f0-9]{64}", str(preview.get("request_hash", ""))
    ):
        raise DataRequestError("Execution intent preview is incomplete.")
    return preview


@dataclass(frozen=True)
class SimulationAccountReceipt:
    account_id: UUID
    created: bool
    currency: str
    initial_equity: str
    cash_balance: str
    current_equity: str
    account_version: int
    status: str
    created_at: str
    updated_at: str


def create_simulation_account(
    *, user_id: UUID, currency: str, initial_equity: str
) -> SimulationAccountReceipt:
    """Create or idempotently retrieve the owner's explicit virtual account."""
    rows = _rpc(
        "create_simulation_account",
        {
            "p_user_id": str(user_id),
            "p_currency": currency,
            "p_initial_equity": initial_equity,
        },
    )
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise DataRequestError("Simulation account could not be persisted.")
    row = rows[0]
    required = {
        "account_id", "created", "currency", "initial_equity", "cash_balance",
        "current_equity", "account_version", "status", "created_at", "updated_at",
    }
    if not required.issubset(row):
        raise DataRequestError("Simulation account response is incomplete.")
    try:
        return SimulationAccountReceipt(
            account_id=UUID(str(row["account_id"])),
            created=row["created"] is True,
            currency=str(row["currency"]),
            initial_equity=str(row["initial_equity"]),
            cash_balance=str(row["cash_balance"]),
            current_equity=str(row["current_equity"]),
            account_version=int(row["account_version"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )
    except (TypeError, ValueError) as exc:
        raise DataRequestError("Simulation account response is invalid.") from exc


def list_simulation_accounts(*, user_id: UUID) -> list[dict[str, Any]]:
    """Return only accounts belonging to the supplied authenticated owner."""
    rows = _rpc("get_simulation_accounts", {"p_user_id": str(user_id)})
    if not isinstance(rows, list):
        raise DataRequestError("Simulation accounts could not be loaded.")
    required = {
        "account_id", "currency", "initial_equity", "cash_balance",
        "current_equity", "account_version", "status", "created_at", "updated_at",
    }
    if any(not isinstance(row, dict) or not required.issubset(row) for row in rows):
        raise DataRequestError("Simulation account list is incomplete.")
    return rows
