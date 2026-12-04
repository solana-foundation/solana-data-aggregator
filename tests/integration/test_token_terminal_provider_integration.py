"""Integration tests for the Token Terminal provider."""

from __future__ import annotations

import os

import pytest
from dotenv import load_dotenv

from metrics.network import Network, NetworkMetricType
from metrics.overview import Overview, OverviewMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.token_terminal import TokenTerminal

load_dotenv()
API_KEY = os.environ.get("TOKEN_TERMINAL_API_KEY")


@pytest.mark.integration
def test_get_stablecoin_circulating_supply_live_api() -> None:
    """Calls Token Terminal API directly and validates response mapping."""
    if not API_KEY:
        pytest.skip(
            "Set TOKEN_TERMINAL_API_KEY to run live Token Terminal integration tests."
        )

    provider = TokenTerminal(api_key=API_KEY)
    metric = provider.get_metric(
        metric="stablecoin_circulating_supply",
        date="2025-01-01",
        chain="solana",
    )

    assert metric is not None
    assert isinstance(metric, Stablecoin)
    assert metric.metric_type == StablecoinMetricType.CIRCULATING_SUPPLY
    assert metric.value >= 0


@pytest.mark.integration
def test_get_validator_count_live_api() -> None:
    """Validator count is served on the network page and must be a positive count."""
    if not API_KEY:
        pytest.skip(
            "Set TOKEN_TERMINAL_API_KEY to run live Token Terminal integration tests."
        )

    provider = TokenTerminal(api_key=API_KEY)
    metric = provider.get_metric(
        metric="network_validator_count",
        date="2025-01-01",
        chain="solana",
    )

    assert metric is not None
    assert isinstance(metric, Network)
    assert metric.metric_type == NetworkMetricType.VALIDATOR_COUNT
    assert metric.value > 0


@pytest.mark.integration
@pytest.mark.parametrize(
    ("metric", "metric_type", "low", "high"),
    [
        ("overview_app_revenue", OverviewMetricType.APP_REVENUE, 10_000, 100_000_000),
        ("overview_slots", OverviewMetricType.SLOTS, 150_000, 250_000),
        (
            "overview_non_vote_tx_count_success",
            OverviewMetricType.TX_COUNT_NON_VOTE_SUCCESS,
            10_000_000,
            500_000_000,
        ),
        (
            "overview_non_vote_tx_count_failed",
            OverviewMetricType.TX_COUNT_NON_VOTE_FAILED,
            1_000_000,
            500_000_000,
        ),
        (
            "overview_compute_units",
            OverviewMetricType.COMPUTE_UNITS,
            5_000_000,
            100_000_000,
        ),
    ],
)
def test_overview_metrics_live_api(
    metric: str, metric_type: OverviewMetricType, low: int, high: int
) -> None:
    """Each new overview metric resolves against the live API and is in range.

    The bounds are wide on purpose: they catch a wrong metric_id or value_field,
    which would otherwise surface as an empty series rather than an error.
    """
    if not API_KEY:
        pytest.skip(
            "Set TOKEN_TERMINAL_API_KEY to run live Token Terminal integration tests."
        )

    provider = TokenTerminal(api_key=API_KEY)
    result = provider.get_metric(metric=metric, date="2026-08-03", chain="solana")

    assert result is not None
    assert isinstance(result, Overview)
    assert result.metric_type == metric_type
    assert low < result.value < high


@pytest.mark.integration
def test_get_overview_fees_live_api() -> None:
    """Overview fees are returned in SOL."""
    if not API_KEY:
        pytest.skip(
            "Set TOKEN_TERMINAL_API_KEY to run live Token Terminal integration tests."
        )

    provider = TokenTerminal(api_key=API_KEY)
    metric = provider.get_metric(
        metric="overview_fees",
        date="2025-01-01",
        chain="solana",
    )

    assert metric is not None
    assert isinstance(metric, Overview)
    assert metric.metric_type == OverviewMetricType.FEES
    assert metric.unit == "SOL"
    assert 100 < metric.value < 1_000_000


@pytest.mark.integration
@pytest.mark.parametrize("date", ["2025-01-01", "2026-11-09"])
def test_stablecoin_transfer_volume_live_api(date: str) -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    provider = TokenTerminal(api_key=API_KEY)
    metric = provider.get_metric("stablecoin_transfer_volume", date, "solana")
    assert isinstance(metric, Stablecoin)
    assert metric.metric_type == StablecoinMetricType.TRANSFER_VOLUME
    assert metric.unit == "USD"
    assert metric.value > 0


@pytest.mark.integration
@pytest.mark.parametrize("metric", ["defi_dex_count", "stablecoin_count"])
@pytest.mark.parametrize("date", ["2025-01-01", "2026-11-15"])
def test_positive_coverage_counts_live_api(metric: str, date: str) -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    provider = TokenTerminal(api_key=API_KEY)
    result = provider.get_metric(metric, date, "solana")
    assert result is not None
    assert result.value > 0
    assert result.value == int(result.value)


@pytest.mark.integration
@pytest.mark.parametrize("date", ["2024-08-01", "2026-11-15"])
def test_lending_metrics_live_api(date: str) -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    provider = TokenTerminal(api_key=API_KEY)
    results = {
        metric: provider.get_metric(metric, date, "solana")
        for metric in provider._LENDING_METRIC_TYPE_MAP
    }
    assert all(result is not None for result in results.values())
    deposits = results["lending_total_deposits"].value
    borrowed = results["lending_total_borrowed"].value
    utilization = results["lending_utilization_rate"].value
    assert deposits > 0
    assert 0 <= borrowed <= deposits
    assert utilization == pytest.approx(100 * borrowed / deposits)


@pytest.mark.integration
@pytest.mark.parametrize("date", ["2025-01-01", "2026-11-15"])
def test_stablecoin_transfer_count_live_api(date: str) -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    provider = TokenTerminal(api_key=API_KEY)
    result = provider.get_metric("stablecoin_transfer_count", date, "solana")
    assert isinstance(result, Stablecoin)
    assert result.metric_type == StablecoinMetricType.TRANSFER_COUNT
    assert result.value > 0
    assert result.value == int(result.value)


@pytest.mark.integration
@pytest.mark.parametrize("date", ["2025-01-01", "2026-11-15"])
def test_network_average_tps_live_api(date: str) -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    provider = TokenTerminal(api_key=API_KEY)
    result = provider.get_metric("network_avg_tps", date, "solana")
    assert isinstance(result, Network)
    assert result.metric_type == NetworkMetricType.AVG_TPS
    assert result.unit == "TPS"
    assert 0 < result.value < 100000


@pytest.mark.integration
def test_stablecoin_supply_by_token_live_api() -> None:
    if not API_KEY:
        pytest.skip("Set TOKEN_TERMINAL_API_KEY to run live integration tests.")
    rows = TokenTerminal(api_key=API_KEY).fetch_stablecoin_supply_by_token(
        "2026-11-15", "2026-11-15"
    )
    assert rows
    assert all(row["date"] == "2026-11-15" and row["value"] > 0 for row in rows)
    assert any(
        row["mint_address"] == "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        and row["token"] == "USDC"
        for row in rows
    )
