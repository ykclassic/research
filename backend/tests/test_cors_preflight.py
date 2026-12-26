import logging

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.parametrize(
    "origin",
    [
        "https://research-dusky-six.vercel.app",
        "https://research-4b5hls8o8-tech-solut-hub.vercel.app",
        "https://research-git-main-tech-solut-hub.vercel.app",
        "https://research-tech-solut-hub.vercel.app",
    ],
)
def test_known_profitforge_vercel_origins_pass_credentialed_preflight(origin: str) -> None:
    response = TestClient(app).options(
        "/api/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"


def test_rejected_cors_preflight_logs_origin_and_requested_headers(caplog: pytest.LogCaptureFixture) -> None:
    origin = "https://untrusted-example.invalid"
    with caplog.at_level(logging.WARNING, logger="app.main"):
        response = TestClient(app).options(
            "/api/auth/login",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )

    assert response.status_code == 400
    assert "CORS preflight rejected" in caplog.text
    assert origin in caplog.text
    assert "requested_method=POST" in caplog.text
    assert "requested_headers=content-type,x-csrf-token" in caplog.text
