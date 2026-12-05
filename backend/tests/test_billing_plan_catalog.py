from unittest.mock import Mock

from app.services import entitlement


FEATURE_IDS = [
    "advanced_portfolio_analytics",
    "advanced_research",
    "ai_research",
    "api",
    "backtesting",
    "basic_portfolio",
    "copilot_deep_research",
    "copilot_multi_step",
    "core_research",
    "enhanced_signal",
    "exports",
    "mcp",
    "phase10_intelligence",
    "scanner",
    "scheduled_workflows",
    "signal_intelligence",
    "signal_intelligence_analytics",
    "strategy_builder",
    "team_workspaces",
    "watchlists",
    "webhooks",
]

FREE_FEATURES = {
    "core_research",
    "watchlists",
    "basic_portfolio",
    "signal_intelligence",
    "ai_research",
}

PRO_EXCLUDED_FEATURES = {
    "advanced_portfolio_analytics",
    "mcp",
    "api",
    "exports",
    "advanced_research",
    "phase10_intelligence",
}

PRO_RETAINED_FEATURES_RESTORED_BY_MIGRATION = {
    "team_workspaces",
    "webhooks",
    "copilot_multi_step",
}

PREMIUM_FEATURES = set(FEATURE_IDS)


def _catalog_payloads():
    plans = [
        {"id": "free", "name": "Free"},
        {"id": "pro", "name": "Pro"},
        {"id": "premium", "name": "Premium / Professional"},
    ]
    enabled_by_plan = {
        "free": FREE_FEATURES,
        "pro": set(FEATURE_IDS) - PRO_EXCLUDED_FEATURES,
        "premium": PREMIUM_FEATURES,
    }
    plan_features = [
        {
            "plan_id": plan_id,
            "feature_id": feature_id,
            "enabled": feature_id in enabled_features,
        }
        for plan_id, enabled_features in enabled_by_plan.items()
        for feature_id in FEATURE_IDS
    ]
    return {
        "billing_plans": plans,
        "billing_features": [{"id": feature_id} for feature_id in FEATURE_IDS],
        "billing_plan_features": plan_features,
    }


def _mock_catalog_requests(monkeypatch, payloads):
    def request(method, path, *args, **kwargs):
        response = Mock()
        response.json.return_value = payloads[path]
        return response

    monkeypatch.setattr(entitlement, "_request", request)


def test_billing_plan_catalog_matches_approved_tier_matrix(monkeypatch):
    _mock_catalog_requests(monkeypatch, _catalog_payloads())

    catalog = entitlement.get_billing_plan_catalog("test-token")
    plans = {plan["id"]: plan for plan in catalog}

    assert set(plans["free"]["features"]) == set(FEATURE_IDS)
    assert set(plans["pro"]["features"]) == set(FEATURE_IDS)
    assert set(plans["premium"]["features"]) == set(FEATURE_IDS)

    assert sum(plans["free"]["features"].values()) == 5
    assert sum(plans["pro"]["features"].values()) == 15
    assert sum(plans["premium"]["features"].values()) == 21

    assert {
        feature_id
        for feature_id, enabled in plans["pro"]["features"].items()
        if not enabled
    } == PRO_EXCLUDED_FEATURES

    assert PRO_RETAINED_FEATURES_RESTORED_BY_MIGRATION <= {
        feature_id
        for feature_id, enabled in plans["pro"]["features"].items()
        if enabled
    }

    assert {
        feature_id
        for feature_id, enabled in plans["free"]["features"].items()
        if enabled
    } == FREE_FEATURES

    assert all(plans["premium"]["features"].values())


def test_billing_plan_catalog_defaults_missing_plan_feature_rows_to_false(monkeypatch):
    payloads = {
        "billing_plans": [{"id": "pro", "name": "Pro"}],
        "billing_features": [{"id": "enhanced_signal"}, {"id": "webhooks"}],
        "billing_plan_features": [
            {"plan_id": "pro", "feature_id": "enhanced_signal", "enabled": True},
        ],
    }
    _mock_catalog_requests(monkeypatch, payloads)

    catalog = entitlement.get_billing_plan_catalog("test-token")

    assert catalog[0]["features"] == {
        "enhanced_signal": True,
        "webhooks": False,
    }
