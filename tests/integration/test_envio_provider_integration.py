"""Integration tests for the Envio provider."""

from __future__ import annotations

import datetime

import pytest

from metrics.network import Network, NetworkMetricType
from metrics.overview import Overview, OverviewMetricType
from providers.envio import Envio

# A day is published only once all its slots are indexed, so stay a few days
# back from today.
_END = datetime.date.today() - datetime.timedelta(days=3)
_START = _END - datetime.timedelta(days=6)


@pytest.mark.integration
def test_fetch_rows_all_metrics_live_api() -> None:
    """Calls the Envio GraphQL endpoint and validates every metric over a week."""
    provider = Envio()

    for metric in Envio.METRIC_MAP:
        rows = provider.fetch_rows(metric, _START.isoformat(), _END.isoformat())
        assert len(rows) == 7, metric
        for row in rows:
            assert _START.isoformat() <= row["date"] <= _END.isoformat()
            assert isinstance(row["value"], float)
            assert row["value"] > 0


@pytest.mark.integration
def test_avg_tps_matches_non_vote_counts_live_api() -> None:
    """Average TPS is (successful + failed) non-vote transactions / 86,400."""
    provider = Envio()
    start, end = _START.isoformat(), _END.isoformat()

    success = provider.fetch_rows("overview_non_vote_tx_count_success", start, end)
    failed = provider.fetch_rows("overview_non_vote_tx_count_failed", start, end)
    tps = provider.fetch_rows("network_avg_tps", start, end)

    for s, f, t in zip(success, failed, tps):
        assert s["date"] == f["date"] == t["date"]
        assert t["value"] == pytest.approx((s["value"] + f["value"]) / 86400)


@pytest.mark.integration
def test_get_metric_overview_slots_live_api() -> None:
    provider = Envio()
    metric = provider.get_metric("overview_slots", _END.isoformat(), "solana")

    assert metric is not None
    assert isinstance(metric, Overview)
    assert metric.metric_type == OverviewMetricType.SLOTS
    assert metric.value > 0


@pytest.mark.integration
def test_get_metric_avg_tps_live_api() -> None:
    provider = Envio()
    metric = provider.get_metric("network_avg_tps", _END.isoformat(), "solana")

    assert metric is not None
    assert isinstance(metric, Network)
    assert metric.metric_type == NetworkMetricType.AVG_TPS
    assert metric.value > 0


@pytest.mark.integration
def test_coverage_starts_2026_01_04_live_api() -> None:
    """The first published day is 2026-01-04; earlier days are not returned."""
    provider = Envio()
    rows = provider.fetch_rows("overview_slots", "2026-01-01", "2026-01-05")

    assert [r["date"] for r in rows] == ["2026-01-04", "2026-01-05"]
