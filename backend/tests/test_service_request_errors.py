from __future__ import annotations

import httpx
import pytest

from app.services import supabase_data


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (404, supabase_data.DataNotFoundError),
        (409, supabase_data.DataConflictError),
        (429, supabase_data.DataUnavailableError),
        (503, supabase_data.DataUnavailableError),
    ],
)
def test_service_request_classifies_database_failures(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    expected_error: type[Exception],
) -> None:
    monkeypatch.setattr(supabase_data.settings, "supabase_url", "https://database.example")
    monkeypatch.setattr(
        supabase_data.settings,
        "supabase_service_role_key",
        "test-service-role-key",
    )
    monkeypatch.setattr(
        supabase_data.httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            status_code,
            json={"message": "Database operation failed."},
        ),
    )

    with pytest.raises(expected_error):
        supabase_data.service_request("POST", "rpc/test_operation", json={})


def test_service_request_does_not_expose_authorization_response_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(supabase_data.settings, "supabase_url", "https://database.example")
    monkeypatch.setattr(
        supabase_data.settings,
        "supabase_service_role_key",
        "test-service-role-key",
    )
    monkeypatch.setattr(
        supabase_data.httpx,
        "request",
        lambda *args, **kwargs: httpx.Response(
            403,
            json={"message": "permission denied: internal database detail"},
        ),
    )

    with pytest.raises(supabase_data.DataRequestError) as raised:
        supabase_data.service_request("POST", "rpc/test_operation", json={})

    assert "internal database detail" not in str(raised.value)
