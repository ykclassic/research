from __future__ import annotations

import pytest

from app.services.execution_simulator import (
    SimulatedExecutionOrchestrator,
    SimulatedExchangeAdapter,
    SimulatedOrder,
    SimulatedOutcome,
    SimulationError,
)


def make_order(**overrides) -> SimulatedOrder:
    values = {
        "client_order_id": "client-1",
        "idempotency_key": "idem-1",
        "symbol": "BTC/USDT",
        "side": "BUY",
        "quantity": 0.02,
        "limit_price": 65000.0,
    }
    values.update(overrides)
    return SimulatedOrder(**values)


def test_simulator_blocks_missing_approval_or_failed_risk() -> None:
    adapter = SimulatedExchangeAdapter()
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    first = orchestrator.submit(make_order(), approval_valid=False, risk_revalidated=True)
    assert first.status == "BLOCKED"
    assert first.reason_code == "APPROVAL_INVALID"
    assert adapter.submission_count == {}

    second = orchestrator.submit(
        make_order(client_order_id="client-2", idempotency_key="idem-2"),
        approval_valid=True, risk_revalidated=False,
    )
    assert second.reason_code == "RISK_REVALIDATION_FAILED"
    assert adapter.submission_count == {}


def test_non_simulation_mode_is_always_blocked() -> None:
    adapter = SimulatedExchangeAdapter()
    receipt = SimulatedExecutionOrchestrator(adapter).submit(
        make_order(), approval_valid=True, risk_revalidated=True, mode="LIVE"
    )
    assert receipt.status == "BLOCKED"
    assert receipt.reason_code == "LIVE_SUBMISSION_DISABLED"
    assert adapter.submission_count == {}


def test_successful_filled_submission_returns_complete_receipt() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter(fill_price=64999.5)
    receipt = SimulatedExecutionOrchestrator(adapter).submit(
        order, approval_valid=True, risk_revalidated=True
    )
    assert receipt.status == "FILLED"
    assert receipt.client_order_id == order.client_order_id
    assert receipt.provider_order_id and receipt.provider_order_id.startswith("SIM-")
    assert receipt.filled_quantity == order.quantity
    assert receipt.average_fill_price == 64999.5
    assert receipt.reason_code is None


@pytest.mark.parametrize(
    ("outcome", "expected_status", "expected_filled", "has_fill_price"),
    [
        (SimulatedOutcome.ACCEPTED, "ACCEPTED", 0.0, False),
        (SimulatedOutcome.PARTIAL_FILL, "PARTIALLY_FILLED", 0.01, True),
        (SimulatedOutcome.FILLED, "FILLED", 0.02, True),
    ],
)
def test_submission_outcomes_are_explicitly_mapped(
    outcome, expected_status, expected_filled, has_fill_price
) -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({order.client_order_id: outcome})
    receipt = SimulatedExecutionOrchestrator(adapter).submit(
        order, approval_valid=True, risk_revalidated=True
    )
    assert receipt.status == expected_status
    assert receipt.filled_quantity == pytest.approx(expected_filled)
    assert (receipt.average_fill_price is not None) is has_fill_price


def test_explicit_venue_rejection_is_terminal_and_not_retried() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({
        order.client_order_id: SimulatedOutcome.REJECTED
    })
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    receipt = orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    assert receipt.status == "REJECTED"
    assert receipt.reason_code == "VENUE_REJECTED"
    assert adapter.submission_count[order.client_order_id] == 1
    assert orchestrator.submit(order, approval_valid=True, risk_revalidated=True) == receipt
    assert adapter.submission_count[order.client_order_id] == 1


def test_duplicate_idempotency_key_returns_same_receipt_without_resubmit() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter()
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    first = orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    second = orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    assert first == second
    assert adapter.submission_count[order.client_order_id] == 1


def test_idempotency_key_cannot_be_reused_for_changed_order() -> None:
    orchestrator = SimulatedExecutionOrchestrator(SimulatedExchangeAdapter())
    orchestrator.submit(make_order(), approval_valid=True, risk_revalidated=True)
    with pytest.raises(SimulationError, match="IDEMPOTENCY_KEY_REUSED"):
        orchestrator.submit(
            make_order(quantity=0.03), approval_valid=True, risk_revalidated=True
        )


def test_ambiguous_submission_reconciles_without_resubmission() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({
        order.client_order_id: SimulatedOutcome.TIMEOUT_AFTER_SUBMIT
    })
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    first = orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    assert first.status == "UNKNOWN_RECONCILIATION_REQUIRED"
    assert orchestrator.submit(order, approval_valid=True, risk_revalidated=True) == first
    assert adapter.submission_count[order.client_order_id] == 1

    reconciled = orchestrator.reconcile(order)
    assert reconciled.status == "ACCEPTED"
    assert reconciled.provider_order_id is not None
    assert adapter.submission_count[order.client_order_id] == 1

    # Repeated reconciliation is read-only and stable.
    assert orchestrator.reconcile(order) == reconciled
    assert adapter.submission_count[order.client_order_id] == 1


def test_reconciliation_rejects_changed_order_fingerprint() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({
        order.client_order_id: SimulatedOutcome.TIMEOUT_AFTER_SUBMIT
    })
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    orchestrator.submit(order, approval_valid=True, risk_revalidated=True)

    with pytest.raises(SimulationError, match="RECONCILIATION_ORDER_DOES_NOT_MATCH"):
        orchestrator.reconcile(make_order(limit_price=65100.0))
    assert adapter.submission_count[order.client_order_id] == 1


def test_reconciliation_with_no_visible_provider_order_stays_unknown() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter()
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    # Simulate an ambiguous provider lookup by removing the in-memory record.
    adapter._orders.clear()

    receipt = orchestrator.reconcile(order)
    assert receipt.status == "UNKNOWN_RECONCILIATION_REQUIRED"
    assert receipt.reason_code == "PROVIDER_ORDER_NOT_YET_VISIBLE"
    assert adapter.submission_count[order.client_order_id] == 1
    assert orchestrator.submit(order, approval_valid=True, risk_revalidated=True) == receipt
    assert adapter.submission_count[order.client_order_id] == 1


def test_timeout_before_submit_is_not_retried_automatically() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({
        order.client_order_id: SimulatedOutcome.TIMEOUT_BEFORE_SUBMIT
    })
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    receipt = orchestrator.submit(order, approval_valid=True, risk_revalidated=True)
    assert receipt.status == "NOT_SUBMITTED"
    assert receipt.reason_code == "SIMULATED_TIMEOUT_BEFORE_SUBMIT"
    assert orchestrator.submit(order, approval_valid=True, risk_revalidated=True) == receipt
    assert adapter.submission_count[order.client_order_id] == 1


def test_provider_unavailable_fails_without_fake_order_id() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter({
        order.client_order_id: SimulatedOutcome.PROVIDER_UNAVAILABLE
    })
    receipt = SimulatedExecutionOrchestrator(adapter).submit(
        order, approval_valid=True, risk_revalidated=True
    )
    assert receipt.status == "NOT_SUBMITTED"
    assert receipt.provider_order_id is None
    assert receipt.reason_code == "SIMULATED_PROVIDER_UNAVAILABLE"


def test_reconciliation_requires_prior_submission() -> None:
    order = make_order()
    orchestrator = SimulatedExecutionOrchestrator(SimulatedExchangeAdapter())
    with pytest.raises(SimulationError, match="NO_PRIOR_SUBMISSION"):
        orchestrator.reconcile(order)


@pytest.mark.parametrize("field", ["quantity", "limit_price"])
@pytest.mark.parametrize("bad_value", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_order_validation_rejects_non_positive_and_non_finite_values(field, bad_value) -> None:
    with pytest.raises(ValueError):
        make_order(**{field: bad_value})


def test_order_validation_rejects_boolean_numeric_values() -> None:
    with pytest.raises(ValueError):
        make_order(quantity=True)


def test_live_mode_never_returns_a_prior_simulated_fill() -> None:
    order = make_order()
    adapter = SimulatedExchangeAdapter()
    orchestrator = SimulatedExecutionOrchestrator(adapter)
    simulated = orchestrator.submit(
        order, approval_valid=True, risk_revalidated=True
    )
    assert simulated.status == "FILLED"

    live_attempt = orchestrator.submit(
        order, approval_valid=True, risk_revalidated=True, mode="LIVE"
    )
    assert live_attempt.status == "BLOCKED"
    assert live_attempt.reason_code == "LIVE_SUBMISSION_DISABLED"
    assert adapter.submission_count[order.client_order_id] == 1


def test_idempotency_fingerprint_is_unambiguous_for_delimiter_strings() -> None:
    orchestrator = SimulatedExecutionOrchestrator(SimulatedExchangeAdapter())
    orchestrator.submit(
        make_order(client_order_id="client|BTC", symbol="USDT"),
        approval_valid=True,
        risk_revalidated=True,
    )
    with pytest.raises(SimulationError, match="IDEMPOTENCY_KEY_REUSED"):
        orchestrator.submit(
            make_order(client_order_id="client", symbol="BTC|USDT"),
            approval_valid=True,
            risk_revalidated=True,
        )


def test_order_validation_rejects_integer_values_too_large_for_float() -> None:
    with pytest.raises(ValueError, match="finite positive"):
        make_order(quantity=10**1000)


@pytest.mark.parametrize("bad_fill_price", [0, -1, float("nan"), float("inf"), -float("inf")])
def test_adapter_rejects_invalid_fill_price(bad_fill_price) -> None:
    with pytest.raises(ValueError, match="Fill price"):
        SimulatedExchangeAdapter(fill_price=bad_fill_price)


def test_order_validation_rejects_invalid_side() -> None:
    with pytest.raises(ValueError, match="BUY/SELL"):
        make_order(side="HOLD")
