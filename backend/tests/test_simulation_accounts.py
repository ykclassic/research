from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import execution as execution_api
from app.api.auth import UserResponse
from app.main import app
from app.services.entitlement import FeatureNotEntitledError
from app.services.supabase_data import DataConflictError, DataUnavailableError


USER = UserResponse(
    id="4e8e4b1a-8a0a-4f68-8b34-18e1455a09f4",
    email="simulation@example.com",
    account_status="active",
)
ACCOUNT_ID = "0d64c25d-a3d2-46c6-9ed2-ff1a7c3d8431"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    app.dependency_overrides.clear()
    app.dependency_overrides[execution_api.get_current_user] = lambda: USER
    app.dependency_overrides[execution_api._require_csrf] = lambda: None
    monkeypatch.setattr(
        execution_api,
        "require_feature",
        lambda token, user_id, feature: {
            "plan_id": "free",
            "features": {"paper_trade_simulation": True},
        } if feature == "paper_trade_simulation" else {},
    )
    with TestClient(app) as test_client:
        test_client.cookies.set("mr_access_token", "test-session-token")
        yield test_client
    app.dependency_overrides.clear()


def _account_row() -> dict:
    return {
        "account_id": ACCOUNT_ID,
        "currency": "USD",
        "initial_equity": "10000.0000000000",
        "cash_balance": "10000.0000000000",
        "current_equity": "10000.0000000000",
        "account_version": 1,
        "status": "ACTIVE",
        "created_at": "2026-12-19T20:00:00+00:00",
        "updated_at": "2026-12-19T20:00:00+00:00",
    }


def test_simulation_account_create_requires_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides.clear()
    monkeypatch.setattr(
        execution_api,
        "require_feature",
        lambda *args, **kwargs: {"plan_id": "free", "features": {"paper_trade_simulation": True}},
    )
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/execution/simulation/accounts",
            json={"currency": "USD", "initial_equity": "10000"},
        )
    assert response.status_code == 401
    app.dependency_overrides.clear()


def test_simulation_account_creation_requires_csrf(client: TestClient) -> None:
    app.dependency_overrides[execution_api._require_csrf] = lambda: (_ for _ in ()).throw(
        HTTPException(status_code=403, detail="CSRF validation failed.")
    )
    response = client.post(
        "/api/execution/simulation/accounts",
        json={"currency": "USD", "initial_equity": "10000"},
    )
    assert response.status_code == 403


def test_simulation_account_uses_distinct_entitlement(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def require(_token: str, _user_id: str, feature: str):
        seen.append(feature)
        raise FeatureNotEntitledError(feature, "free")

    monkeypatch.setattr(execution_api, "require_feature", require)
    response = client.get("/api/execution/simulation/accounts")
    assert response.status_code == 403
    assert seen == ["paper_trade_simulation"]


@pytest.mark.parametrize(
    "payload",
    [
        {"currency": "usd", "initial_equity": "10000"},
        {"currency": "US", "initial_equity": "10000"},
        {"currency": "USD", "initial_equity": "0"},
        {"currency": "USD", "initial_equity": "-1"},
        {"currency": "USD", "initial_equity": "NaN"},
        {"currency": "USD", "initial_equity": "Infinity"},
        {"currency": "USD", "initial_equity": "10000", "user_id": USER.id},
        {"currency": "USD", "initial_equity": "10000", "account_id": ACCOUNT_ID},
    ],
)
def test_simulation_account_request_rejects_invalid_or_client_owned_fields(payload: dict) -> None:
    from app.models.execution import SimulationAccountCreate

    with pytest.raises(ValidationError):
        SimulationAccountCreate.model_validate(payload)


def test_create_simulation_account_persists_explicit_user_supplied_equity(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(
        execution_api,
        "create_simulation_account",
        lambda **kwargs: calls.append(kwargs) or type(
            "Receipt",
            (),
            {
                "account_id": UUID(ACCOUNT_ID),
                "created": True,
                "currency": "USD",
                "initial_equity": "10000.0000000000",
                "cash_balance": "10000.0000000000",
                "current_equity": "10000.0000000000",
                "account_version": 1,
                "status": "ACTIVE",
                "created_at": "2026-12-19T20:00:00+00:00",
                "updated_at": "2026-12-19T20:00:00+00:00",
            },
        )(),
    )
    monkeypatch.setattr(
        execution_api,
        "list_simulation_accounts",
        lambda **kwargs: [_account_row()],
    )

    response = client.post(
        "/api/execution/simulation/accounts",
        json={"currency": "USD", "initial_equity": "10000"},
    )

    assert response.status_code == 201
    assert response.json()["account_id"] == ACCOUNT_ID
    assert response.json()["initial_equity"] == "10000.0000000000"
    assert calls == [{
        "user_id": UUID(USER.id),
        "currency": "USD",
        "initial_equity": "10000",
    }]


def test_simulation_account_list_is_scoped_to_authenticated_user(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(
        execution_api,
        "list_simulation_accounts",
        lambda **kwargs: calls.append(kwargs) or [_account_row()],
    )

    response = client.get("/api/execution/simulation/accounts")

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert calls == [{"user_id": UUID(USER.id)}]


def test_simulation_account_creation_does_not_call_live_execution_entitlement(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def require(_token: str, _user_id: str, feature: str):
        seen.append(feature)
        return {"plan_id": "free", "features": {feature: True}}

    monkeypatch.setattr(execution_api, "require_feature", require)
    monkeypatch.setattr(
        execution_api,
        "create_simulation_account",
        lambda **kwargs: type("Receipt", (), {"account_id": UUID(ACCOUNT_ID), "created": True, "currency": "USD", "initial_equity": "10000.0000000000", "cash_balance": "10000.0000000000", "current_equity": "10000.0000000000", "account_version": 1, "status": "ACTIVE", "created_at": "2026-12-19T20:00:00+00:00", "updated_at": "2026-12-19T20:00:00+00:00"})(),
    )
    monkeypatch.setattr(execution_api, "list_simulation_accounts", lambda **kwargs: [_account_row()])

    response = client.post(
        "/api/execution/simulation/accounts",
        json={"currency": "USD", "initial_equity": "10000"},
    )

    assert response.status_code == 201
    assert seen == ["paper_trade_simulation"]



def test_simulation_account_conflict_returns_409(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def conflict(**kwargs):
        raise DataConflictError("account already exists")

    monkeypatch.setattr(execution_api, "create_simulation_account", conflict)
    response = client.post(
        "/api/execution/simulation/accounts",
        json={"currency": "USD", "initial_equity": "10000"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "A simulation account with this currency already exists with different initialization details."
    )


def test_simulation_account_storage_failure_returns_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(**kwargs):
        raise DataUnavailableError("database unavailable")

    monkeypatch.setattr(execution_api, "create_simulation_account", unavailable)
    response = client.post(
        "/api/execution/simulation/accounts",
        json={"currency": "USD", "initial_equity": "10000"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Simulation account storage is temporarily unavailable."
