from types import SimpleNamespace

import pytest

from app.services.enhanced_signal_engine import (
    MINIMUM_RR,
    _decision_status,
    _direction_from_structure,
    _next_confirmation,
    _path_clear,
    _quality_score,
)


def event(kind: str, price: float, status: str = "CONFIRMED"):
    return SimpleNamespace(
        type=kind,
        price=price,
        status=SimpleNamespace(value=status),
    )


def test_direction_uses_latest_structure_break():
    events = [
        event("BOS_BULLISH", 100.0),
        event("CHOCH_BEARISH", 99.0),
    ]
    events[0] = SimpleNamespace(**events[0].__dict__, time=1)
    events[1] = SimpleNamespace(**events[1].__dict__, time=2)

    assert _direction_from_structure(events) == "BEARISH"


def test_path_is_rejected_when_opposing_zone_blocks_target():
    events = [event("ORDER_BLOCK_BEARISH", 110.0, "ACTIVE")]
    assert not _path_clear(events, "BULLISH", 100.0, 120.0)


def test_path_is_clear_without_opposing_zone():
    events = [event("LIQUIDITY_POOL_HIGH", 130.0, "BROKEN")]
    assert _path_clear(events, "BULLISH", 100.0, 120.0)


def test_minimum_rr_is_two():
    assert MINIMUM_RR == 2.0


def test_direction_returns_none_without_structure_evidence():
    assert _direction_from_structure([event("FVG_BULLISH", 100.0)]) is None


def test_news_gate_blocks_high_impact_window(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.api import enhanced_signals

    now = datetime.now(timezone.utc)
    event = SimpleNamespace(importance="high", event_timestamp=now + timedelta(minutes=15))
    news = SimpleNamespace(fundamental_events=(event,), news=())
    monkeypatch.setattr(type(enhanced_signals.news_research), "configured", property(lambda self: True))

    assert enhanced_signals._news_gate_passed(news) is False


def test_news_gate_passes_when_configured_and_no_blackout(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.api import enhanced_signals

    now = datetime.now(timezone.utc)
    event = SimpleNamespace(importance="low", event_timestamp=now + timedelta(hours=4))
    news = SimpleNamespace(fundamental_events=(event,), news=())
    monkeypatch.setattr(type(enhanced_signals.news_research), "configured", property(lambda self: True))

    assert enhanced_signals._news_gate_passed(news) is True


def test_quality_only_failure_produces_wait_confirmation():
    assert _next_confirmation(
        "WAIT",
        (),
        ("displacement_confirmed", "micro_structure_confirmed"),
    ) == "Wait for directional displacement after the sweep."


def test_hard_failure_produces_no_trade_confirmation():
    message = _next_confirmation(
        "NO_TRADE",
        ("minimum_rr_met",),
        (),
    )
    assert "minimum 2R" in message


def test_qualified_requires_no_remaining_confirmation():
    assert _next_confirmation("QUALIFIED", (), ()).startswith("No additional confirmation")



def test_setup_quality_is_independent_of_blocked_target_path():
    checks = {
        "htf_aligned": True,
        "setup_structure_aligned": True,
        "valid_poi": True,
        "premium_discount_valid": True,
        "liquidity_sweep_confirmed": True,
        "displacement_confirmed": True,
        "micro_structure_confirmed": True,
        "entry_location_valid": True,
        "opposing_liquidity_target": True,
        "path_to_target_clear": False,
        "minimum_rr_met": True,
    }

    assert _quality_score(checks) == pytest.approx(1.0)


def test_perfect_quality_score_cannot_override_failed_hard_gate():
    checks = {
        "htf_aligned": True,
        "setup_structure_aligned": True,
        "valid_poi": True,
        "premium_discount_valid": True,
        "liquidity_sweep_confirmed": True,
        "displacement_confirmed": True,
        "micro_structure_confirmed": True,
        "entry_location_valid": True,
        "opposing_liquidity_target": True,
        "path_to_target_clear": False,
        "minimum_rr_met": True,
    }
    quality_score = _quality_score(checks)
    hard_gate_failures = ("path_to_target_clear",)

    assert quality_score == pytest.approx(1.0)
    assert _decision_status(hard_gate_failures, ()) == "NO_TRADE"


def test_quality_factor_failure_waits_only_when_all_hard_gates_pass():
    assert _decision_status((), ("displacement_confirmed",)) == "WAIT"


def test_decision_qualifies_only_when_all_gate_groups_pass():
    assert _decision_status((), ()) == "QUALIFIED"


@pytest.mark.parametrize(
    "failed_gate",
    (
        "path_to_target_clear",
        "opposing_liquidity_target",
        "minimum_rr_met",
        "structural_stop_valid",
        "session_valid",
        "volatility_valid",
        "news_filter_passed",
        "risk_per_trade_policy",
    ),
)
def test_every_failed_hard_gate_overrides_perfect_setup_quality(failed_gate):
    checks = {
        "htf_aligned": True,
        "setup_structure_aligned": True,
        "valid_poi": True,
        "premium_discount_valid": True,
        "liquidity_sweep_confirmed": True,
        "displacement_confirmed": True,
        "micro_structure_confirmed": True,
        "entry_location_valid": True,
    }

    assert _quality_score(checks) == pytest.approx(1.0)
    assert _decision_status((failed_gate,), ()) == "NO_TRADE"
