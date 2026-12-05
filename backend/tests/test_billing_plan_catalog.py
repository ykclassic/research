from unittest.mock import Mock

from app.services import entitlement


def test_billing_plan_catalog_returns_explicit_fail_closed_feature_matrix(monkeypatch):
    payloads = {
        "billing_plans": [
            {"id": "free", "name": "Free"},
            {"id": "pro", "name": "Pro"},
            {"id": "premium", "name": "Premium / Professional"},
        ],
        "billing_features": [
            {"id": "core_research"},
            {"id": "enhanced_signal"},
            {"id": "webhooks"},
        ],
        "billing_plan_features": [
            {"plan_id": "free", "feature_id": "core_research", "enabled": True},
            {"plan_id": "free", "feature_id": "enhanced_signal", "enabled": False},
            {"plan_id": "pro", "feature_id": "core_research", "enabled": True},
            {"plan_id": "pro", "feature_id": "enhanced_signal", "enabled": True},
            {"plan_id": "pro", "feature_id": "webhooks", "enabled": False},
            {"plan_id": "premium", "feature_id": "core_research", "enabled": True},
            {"plan_id": "premium", "feature_id": "enhanced_signal", "enabled": True},
            {"plan_id": "premium", "feature_id": "webhooks", "enabled": True},
        ],
    }

    def request(method, path, *args, **kwargs):
        response = Mock()
        response.json.return_value = payloads[path]
        return response

    monkeypatch.setattr(entitlement, "_request", request)

    catalog = entitlement.get_billing_plan_catalog("test-token")
    plans = {plan["id"]: plan for plan in catalog}

    assert plans["free"]["features"] == {
        "core_research": True,
        "enhanced_signal": False,
        "webhooks": False,
    }
    assert plans["pro"]["features"]["enhanced_signal"] is True
    assert plans["pro"]["features"]["webhooks"] is False
    assert plans["premium"]["features"]["enhanced_signal"] is True
    assert plans["premium"]["features"]["webhooks"] is True


def test_billing_plan_catalog_defaults_missing_plan_feature_rows_to_false(monkeypatch):
    payloads = {
        "billing_plans": [{"id": "pro", "name": "Pro"}],
        "billing_features": [{"id": "enhanced_signal"}, {"id": "webhooks"}],
        "billing_plan_features": [
            {"plan_id": "pro", "feature_id": "enhanced_signal", "enabled": True},
        ],
    }

    def request(method, path, *args, **kwargs):
        response = Mock()
        response.json.return_value = payloads[path]
        return response

    monkeypatch.setattr(entitlement, "_request", request)

    catalog = entitlement.get_billing_plan_catalog("test-token")

    assert catalog[0]["features"] == {
        "enhanced_signal": True,
        "webhooks": False,
    }
