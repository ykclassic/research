from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api import simulation_trading as api
from app.api.auth import UserResponse
from app.main import app

USER = UserResponse(
    id="4e8e4b1a-8a0a-4f68-8b34-18e1455a09f4",
    email="paper@example.com",
    account_status="active",
)
ACCOUNT_ID = UUID("0d64c25d-a3d2-46c6-9ed2-ff1a7c3d8431")
TRADE_ID = UUID("3c6d1c5e-3b67-4e8b-9b2d-47e6f6f9b2a1")
OBSERVED = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    app.dependency_overrides[api.get_current_user] = lambda: USER
    app.dependency_overrides[api._require_csrf] = lambda: None
    seen: list[str] = []

    def require(_token: str, _user_id: str, feature: str):
        seen.append(feature)
        return {"plan_id": "free", "features": {"paper_trade_simulation": True}}

    monkeypatch.setattr(api, "require_feature", require)
    with TestClient(app) as test_client:
        test_client.cookies.set("mr_access_token", "test-session-token")
        yield test_client, seen
    app.dependency_overrides.clear()


def _trade_row(status: str = "OPEN") -> dict:
    return {
        "trade_id": str(TRADE_ID),
        "account_id": str(ACCOUNT_ID),
        "symbol": "BTC/USDT",
        "quote_currency": "USDT",
        "side": "LONG",
        "quantity": "0.01",
        "entry_price": "100000",
        "stop_loss": "99000",
        "take_profit": "102000",
        "status": status,
        "exit_price": "101000" if status == "CLOSED" else None,
        "realized_pnl": "10" if status == "CLOSED" else None,
        "quote_source": "kraken_public",
        "quote_observed_at": OBSERVED.isoformat(),
        "pricing_model": "provider_reference_no_fee_v1",
        "opened_at": OBSERVED.isoformat(),
        "closed_at": OBSERVED.isoformat() if status == "CLOSED" else None,
        "close_reason": "MANUAL" if status == "CLOSED" else None,
    }


def test_create_paper_trade_uses_server_quote_and_simulation_entitlement(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_client, seen = client
    quote_calls: list[str] = []
    open_calls: list[dict] = []

    async def quote(symbol: str):
        quote_calls.append(symbol)
        return Decimal("100000"), "kraken_public", OBSERVED

    monkeypatch.setattr(api, "_fresh_reference_quote", quote)
    monkeypatch.setattr(api, "open_trade", lambda **kwargs: open_calls.append(kwargs) or _trade_row())

    response = test_client.post(
        "/api/execution/simulation/trades",
        json={
            "account_id": str(ACCOUNT_ID),
            "symbol": "BTC/USDT",
            "side": "LONG",
            "quantity": "0.01",
            "expected_entry_price": "100000",
            "stop_loss": "99000",
            "take_profit": "102000",
            "idempotency_key": "paper-trade-test-key-0001",
        },
    )

    assert response.status_code == 201
    assert response.json()["trade_id"] == str(TRADE_ID)
    assert quote_calls == ["BTC/USDT"]
    assert open_calls[0]["user_id"] == UUID(USER.id)
    assert open_calls[0]["entry_price"] == Decimal("100000")
    assert open_calls[0]["expected_entry_price"] == Decimal("100000")
    assert open_calls[0]["quote_currency"] == "USDT"
    assert open_calls[0]["idempotency_key"] == "paper-trade-test-key-0001"
    assert seen == ["paper_trade_simulation"]


def test_list_paper_trades_is_owner_scoped(client, monkeypatch: pytest.MonkeyPatch) -> None:
    test_client, seen = client
    calls: list[dict] = []
    monkeypatch.setattr(
        api,
        "list_trades",
        lambda **kwargs: calls.append(kwargs) or [_trade_row()],
    )

    response = test_client.get("/api/execution/simulation/trades")

    assert response.status_code == 200
    assert response.json()[0]["trade_id"] == str(TRADE_ID)
    assert calls == [{"user_id": UUID(USER.id), "account_id": None}]
    assert seen == ["paper_trade_simulation"]


def test_close_paper_trade_uses_fresh_server_quote(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_client, seen = client
    async def quote(symbol: str):
        assert symbol == "BTC/USDT"
        return Decimal("101000"), "kraken_public", OBSERVED

    close_calls: list[dict] = []
    monkeypatch.setattr(api, "_fresh_reference_quote", quote)
    monkeypatch.setattr(api, "list_trades", lambda **kwargs: [_trade_row()])
    monkeypatch.setattr(
        api,
        "close_trade",
        lambda **kwargs: close_calls.append(kwargs) or {
            "trade_id": str(TRADE_ID),
            "account_id": str(ACCOUNT_ID),
            "status": "CLOSED",
            "entry_price": Decimal("100000"),
            "exit_price": Decimal("101000"),
            "quantity": Decimal("0.01"),
            "side": "LONG",
            "realized_pnl": Decimal("10"),
            "closed_at": OBSERVED.isoformat(),
        },
    )

    response = test_client.post(
        f"/api/execution/simulation/trades/{TRADE_ID}/close",
        json={"close_reason": "MANUAL"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "CLOSED"
    assert close_calls[0]["user_id"] == UUID(USER.id)
    assert close_calls[0]["exit_price"] == Decimal("101000")
    assert seen == ["paper_trade_simulation"]


def test_close_paper_trade_rejects_trade_not_owned_or_not_open(
    client, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_client, _ = client
    monkeypatch.setattr(api, "list_trades", lambda **kwargs: [])

    response = test_client.post(
        f"/api/execution/simulation/trades/{TRADE_ID}/close",
        json={"close_reason": "MANUAL"},
    )

    assert response.status_code == 404


def test_paper_trade_rejects_client_controlled_execution_fields(
    client,
) -> None:
    test_client, _ = client
    response = test_client.post(
        "/api/execution/simulation/trades",
        json={
            "account_id": str(ACCOUNT_ID),
            "symbol": "BTC/USD",
            "side": "LONG",
            "quantity": "0.01",
            "stop_loss": "99000",
            "take_profit": "102000",
            "idempotency_key": "paper-trade-test-key-0002",
            "entry_price": "100000",
            "user_id": USER.id,
            "execution_mode": "LIVE",
        },
    )
    assert response.status_code == 422
