"""Application revenue aggregation and response validation."""

from unittest.mock import patch

import pytest

from metrics.overview import Overview, OverviewMetricType
from providers.token_terminal import TokenTerminal


def row(project, value, date="2026-11-30", chain="solana"):
    return {
        "timestamp": f"{date}T00:00:00.000Z",
        "project_id": project,
        "chain_id": chain,
        "value": value,
    }


def test_app_revenue_includes_issuers_and_new_apps_but_excludes_l1():
    provider = TokenTerminal(api_key="test-key")
    rows = [
        row("solana", 1000),
        row("circle", 100),
        row("tether", 50),
        row("pumpfun", 20),
        row("new-app", 10),
        row("jupiter", -1),
        row("orca", 0, date="2026-11-29"),
        row("pumpfun", 999, date="2026-12-01"),
    ]
    with patch.object(provider, "_get", return_value={"data": rows}) as get:
        assert provider.fetch_rows(
            "overview_app_revenue", "2026-11-28", "2026-11-30"
        ) == [
            {"date": "2026-11-29", "value": 0},
            {"date": "2026-11-30", "value": 179},
        ]
    get.assert_called_once_with(
        "/metrics/revenue",
        params={
            "project_ids": "all",
            "chain_ids": "solana",
            "start": "2026-11-28",
            "end": "2026-11-30",
        },
    )


def test_app_revenue_returns_typed_usd_overview():
    provider = TokenTerminal(api_key="test-key")
    with patch.object(provider, "_get", return_value={"data": [row("pumpfun", 20)]}):
        metric = provider.get_metric("overview_app_revenue", "2026-11-30", "solana")
    assert isinstance(metric, Overview)
    assert metric.metric_type == OverviewMetricType.APP_REVENUE
    assert metric.unit == "USD"
    assert metric.value == 20


@pytest.mark.parametrize("rows", [[], [row("solana", 1000)]])
def test_app_revenue_does_not_invent_zero_when_no_apps_are_served(rows):
    provider = TokenTerminal(api_key="test-key")
    with patch.object(provider, "_get", return_value={"data": rows}):
        assert (
            provider.get_metric("overview_app_revenue", "2026-11-30", "solana") is None
        )


@pytest.mark.parametrize("value", [None, float("nan"), float("inf")])
def test_app_revenue_rejects_missing_or_nonfinite_values(value):
    provider = TokenTerminal(api_key="test-key")
    with patch.object(provider, "_get", return_value={"data": [row("pumpfun", value)]}):
        with pytest.raises(ValueError, match="Invalid application revenue value"):
            provider.fetch_rows("overview_app_revenue", "2026-11-30", "2026-11-30")


@pytest.mark.parametrize(
    "body, message",
    [
        ({"data": [row("pumpfun", 1)], "errors": ["failed"]}, "partial API errors"),
        ({}, "Expected Token Terminal data rows"),
        ({"data": [row("pumpfun", 1)] * 2}, "Duplicate application revenue"),
        ({"data": [row("pumpfun", 1, chain="ethereum")]}, "Unexpected chain"),
    ],
)
def test_app_revenue_rejects_incomplete_or_duplicate_responses(body, message):
    provider = TokenTerminal(api_key="test-key")
    with patch.object(provider, "_get", return_value=body):
        with pytest.raises(ValueError, match=message):
            provider.fetch_rows("overview_app_revenue", "2026-11-30", "2026-11-30")
