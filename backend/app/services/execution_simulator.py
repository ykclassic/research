"""Deterministic exchange simulator for execution lifecycle development.

This module is isolated from the live execution route. It has no network client,
exchange credentials, or live-capable adapter. Its in-memory ledger is a test
harness, not durable execution persistence.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
import math
from typing import Mapping


class SimulatedOutcome(str, Enum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    PARTIAL_FILL = "PARTIAL_FILL"
    FILLED = "FILLED"
    TIMEOUT_BEFORE_SUBMIT = "TIMEOUT_BEFORE_SUBMIT"
    TIMEOUT_AFTER_SUBMIT = "TIMEOUT_AFTER_SUBMIT"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"


class SimulationError(RuntimeError):
    """Base error for deterministic simulation failures."""


class SubmissionOutcomeUnknown(SimulationError):
    """The provider may have accepted the order; reconcile before retrying."""


class SubmissionRejected(SimulationError):
    """The simulated venue explicitly rejected the order."""


class ProviderUnavailable(SimulationError):
    """The simulated venue is unavailable before accepting a request."""


@dataclass(frozen=True)
class SimulatedOrder:
    client_order_id: str
    idempotency_key: str
    symbol: str
    side: str
    quantity: float
    limit_price: float

    def __post_init__(self) -> None:
        if not self.client_order_id.strip() or not self.idempotency_key.strip():
            raise ValueError("Order and idempotency identifiers are required.")
        if not self.symbol.strip() or self.side not in {"BUY", "SELL"}:
            raise ValueError("A symbol and BUY/SELL side are required.")
        if (
            not _is_finite_positive(self.quantity)
            or not _is_finite_positive(self.limit_price)
        ):
            raise ValueError("Quantity and limit price must be finite positive numbers.")


@dataclass(frozen=True)
class SimulatedOrderState:
    client_order_id: str
    provider_order_id: str
    status: str
    requested_quantity: float
    filled_quantity: float
    average_fill_price: float | None
    outcome: str


@dataclass(frozen=True)
class SimulationReceipt:
    status: str
    client_order_id: str
    provider_order_id: str | None
    filled_quantity: float
    average_fill_price: float | None
    reason_code: str | None = None


def _is_finite_positive(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value) and value > 0
    except (OverflowError, TypeError, ValueError):
        return False


def _order_fingerprint(order: SimulatedOrder) -> str:
    # JSON array encoding avoids delimiter-collision ambiguity when string
    # fields contain separator characters such as "|".
    canonical = json.dumps(
        [
            order.client_order_id,
            order.symbol,
            order.side,
            format(order.quantity, ".17g"),
            format(order.limit_price, ".17g"),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def _receipt_from_state(state: SimulatedOrderState) -> SimulationReceipt:
    return SimulationReceipt(
        state.status,
        state.client_order_id,
        state.provider_order_id,
        state.filled_quantity,
        state.average_fill_price,
    )


class SimulatedExchangeAdapter:
    """In-memory venue with deterministic outcomes and client-ID lookup."""

    def __init__(
        self,
        outcomes: Mapping[str, SimulatedOutcome] | None = None,
        fill_price: float | None = None,
    ) -> None:
        if fill_price is not None and not _is_finite_positive(fill_price):
            raise ValueError("Fill price must be a finite positive number.")
        self._outcomes = dict(outcomes or {})
        self._fill_price = fill_price
        self._orders: dict[str, SimulatedOrderState] = {}
        self.submission_count: dict[str, int] = {}

    @staticmethod
    def _provider_id(client_order_id: str) -> str:
        digest = sha256(client_order_id.encode("utf-8")).hexdigest()[:20]
        return f"SIM-{digest}"

    def submit(self, order: SimulatedOrder) -> SimulatedOrderState:
        """Submit once per client ID; ambiguous outcomes are never auto-retried."""
        existing = self._orders.get(order.client_order_id)
        if existing is not None:
            return existing
        self.submission_count[order.client_order_id] = (
            self.submission_count.get(order.client_order_id, 0) + 1
        )

        outcome = self._outcomes.get(order.client_order_id, SimulatedOutcome.FILLED)
        if outcome == SimulatedOutcome.PROVIDER_UNAVAILABLE:
            raise ProviderUnavailable("SIMULATED_PROVIDER_UNAVAILABLE")
        if outcome == SimulatedOutcome.TIMEOUT_BEFORE_SUBMIT:
            raise ProviderUnavailable("SIMULATED_TIMEOUT_BEFORE_SUBMIT")
        if outcome == SimulatedOutcome.REJECTED:
            raise SubmissionRejected("SIMULATED_ORDER_REJECTED")

        provider_id = self._provider_id(order.client_order_id)
        if outcome == SimulatedOutcome.TIMEOUT_AFTER_SUBMIT:
            self._orders[order.client_order_id] = SimulatedOrderState(
                order.client_order_id, provider_id, "ACCEPTED",
                order.quantity, 0.0, None, outcome.value,
            )
            raise SubmissionOutcomeUnknown("SIMULATED_SUBMISSION_OUTCOME_UNKNOWN")

        fill_price = self._fill_price if self._fill_price is not None else order.limit_price
        if outcome == SimulatedOutcome.ACCEPTED:
            state = SimulatedOrderState(
                order.client_order_id, provider_id, "ACCEPTED",
                order.quantity, 0.0, None, outcome.value,
            )
        elif outcome == SimulatedOutcome.PARTIAL_FILL:
            state = SimulatedOrderState(
                order.client_order_id, provider_id, "PARTIALLY_FILLED",
                order.quantity, order.quantity / 2.0, fill_price, outcome.value,
            )
        else:
            state = SimulatedOrderState(
                order.client_order_id, provider_id, "FILLED",
                order.quantity, order.quantity, fill_price, outcome.value,
            )
        self._orders[order.client_order_id] = state
        return state

    def lookup_by_client_order_id(self, client_order_id: str) -> SimulatedOrderState | None:
        """Read-only provider lookup used to reconcile ambiguous outcomes."""
        return self._orders.get(client_order_id)


class SimulatedExecutionOrchestrator:
    """Approval-gated simulator with in-memory idempotency semantics.

    The booleans are deliberately limited to this unit-test harness. They are
    NOT a substitute for loading a persisted owner-bound approval and running
    authoritative risk revalidation in an application workflow.
    """

    def __init__(self, adapter: SimulatedExchangeAdapter) -> None:
        self.adapter = adapter
        self._idempotency: dict[str, tuple[str, SimulationReceipt]] = {}

    def submit(
        self,
        order: SimulatedOrder,
        *,
        approval_valid: bool,
        risk_revalidated: bool,
        mode: str = "SIMULATION",
    ) -> SimulationReceipt:
        # Enforce the mode boundary before consulting the simulation ledger.
        # A prior simulated fill must never be returned as a LIVE-mode result.
        if mode != "SIMULATION":
            return SimulationReceipt(
                "BLOCKED", order.client_order_id, None, 0.0, None,
                "LIVE_SUBMISSION_DISABLED",
            )

        fingerprint = _order_fingerprint(order)
        prior = self._idempotency.get(order.idempotency_key)
        if prior:
            if prior[0] != fingerprint:
                raise SimulationError("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_ORDER")
            return prior[1]
        if not approval_valid:
            return SimulationReceipt(
                "BLOCKED", order.client_order_id, None, 0.0, None,
                "APPROVAL_INVALID",
            )
        if not risk_revalidated:
            return SimulationReceipt(
                "BLOCKED", order.client_order_id, None, 0.0, None,
                "RISK_REVALIDATION_FAILED",
            )

        try:
            state = self.adapter.submit(order)
        except SubmissionOutcomeUnknown:
            receipt = SimulationReceipt(
                "UNKNOWN_RECONCILIATION_REQUIRED", order.client_order_id,
                None, 0.0, None, "SUBMISSION_OUTCOME_UNKNOWN",
            )
        except SubmissionRejected:
            receipt = SimulationReceipt(
                "REJECTED", order.client_order_id, None, 0.0, None,
                "VENUE_REJECTED",
            )
        except ProviderUnavailable as exc:
            code = str(exc) if str(exc) in {
                "SIMULATED_PROVIDER_UNAVAILABLE", "SIMULATED_TIMEOUT_BEFORE_SUBMIT"
            } else "SIMULATED_PROVIDER_UNAVAILABLE"
            receipt = SimulationReceipt(
                "NOT_SUBMITTED", order.client_order_id, None, 0.0, None, code,
            )
        else:
            receipt = _receipt_from_state(state)
        self._idempotency[order.idempotency_key] = (fingerprint, receipt)
        return receipt

    def reconcile(self, order: SimulatedOrder) -> SimulationReceipt:
        """Resolve an ambiguous result via provider lookup; never resubmit."""
        prior = self._idempotency.get(order.idempotency_key)
        if prior is None:
            raise SimulationError("NO_PRIOR_SUBMISSION_TO_RECONCILE")
        if prior[0] != _order_fingerprint(order):
            raise SimulationError("RECONCILIATION_ORDER_DOES_NOT_MATCH_SUBMISSION")

        state = self.adapter.lookup_by_client_order_id(order.client_order_id)
        if state is None:
            # Persist the unresolved state so idempotent retries cannot return
            # an earlier optimistic receipt or silently resubmit the order.
            receipt = SimulationReceipt(
                "UNKNOWN_RECONCILIATION_REQUIRED", order.client_order_id,
                None, 0.0, None, "PROVIDER_ORDER_NOT_YET_VISIBLE",
            )
            self._idempotency[order.idempotency_key] = (prior[0], receipt)
            return receipt

        receipt = _receipt_from_state(state)
        self._idempotency[order.idempotency_key] = (prior[0], receipt)
        return receipt
