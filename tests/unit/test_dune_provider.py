"""Single focused test for stablecoin supply retrieval."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from metrics.overview import OverviewMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.dune import Dune


def test_get_stablecoin_total_supply_returns_stablecoin_metric() -> None:
    provider = Dune(api_key="key", poll_interval=0, timeout=5)

    post_resp = MagicMock()
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {"execution_id": "exec-1"}

    status_resp = MagicMock()
    status_resp.raise_for_status = MagicMock()
    status_resp.json.return_value = {"state": "QUERY_STATE_COMPLETED"}

    results_resp = MagicMock()
    results_resp.raise_for_status = MagicMock()
    results_resp.json.return_value = {
        "result": {"rows": [{"day": "2026-01-01", "total_supply_usd": 5_000_000_000.0}]}
    }

    sentinel_metric = object()

    with (
        patch.object(provider._session, "post", return_value=post_resp),
        patch.object(provider._session, "get", side_effect=[status_resp, results_resp]),
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("stablecoin_total_supply", "2026-01-01", "solana")

    assert result is sentinel_metric
    mock_factory.assert_called_once()
    assert mock_factory.call_args.kwargs["metric_type"] == StablecoinMetricType.TOTAL_SUPPLY
    assert mock_factory.call_args.kwargs["value"] == 5_000_000_000.0


def test_get_stablecoin_circulating_supply_returns_stablecoin_metric() -> None:
    provider = Dune(api_key="key", poll_interval=0, timeout=5)

    post_resp = MagicMock()
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {"execution_id": "exec-1"}

    status_resp = MagicMock()
    status_resp.raise_for_status = MagicMock()
    status_resp.json.return_value = {"state": "QUERY_STATE_COMPLETED"}

    results_resp = MagicMock()
    results_resp.raise_for_status = MagicMock()
    results_resp.json.return_value = {
        "result": {
            "rows": [{"day": "2026-01-01", "circulating_supply_usd": 4_600_000_000.0}]
        }
    }

    sentinel_metric = object()

    with (
        patch.object(provider._session, "post", return_value=post_resp),
        patch.object(provider._session, "get", side_effect=[status_resp, results_resp]),
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("stablecoin_circulating_supply", "2026-01-01", "solana")

    assert result is sentinel_metric
    mock_factory.assert_called_once()
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == StablecoinMetricType.CIRCULATING_SUPPLY
    )
    assert mock_factory.call_args.kwargs["value"] == 4_600_000_000.0


def test_fetch_stablecoin_supply_by_token_reads_circulating_supply_table() -> None:
    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    eurc = "HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr"
    provider = Dune(api_key="key", poll_interval=0, timeout=5)

    post_resp = MagicMock()
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {"execution_id": "exec-1"}

    status_resp = MagicMock()
    status_resp.raise_for_status = MagicMock()
    status_resp.json.return_value = {"state": "QUERY_STATE_COMPLETED"}

    results_resp = MagicMock()
    results_resp.raise_for_status = MagicMock()
    results_resp.json.return_value = {
        "result": {
            "rows": [
                {
                    "day": "2026-01-01",
                    "token_address": usdc,
                    "token_symbol": "USDC",
                    "circulating_supply_usd": 7.3e9,
                },
                {
                    "day": "2026-01-01",
                    "token_address": eurc,
                    "token_symbol": "EURC",
                    "circulating_supply_usd": 8e7,
                },
            ]
        }
    }

    with (
        patch.object(provider._session, "post", return_value=post_resp) as mock_post,
        patch.object(provider._session, "get", side_effect=[status_resp, results_resp]),
    ):
        rows = provider.fetch_stablecoin_supply_by_token("2026-01-01", "2026-01-01")

    sql = mock_post.call_args.kwargs["json"]["sql"]
    assert "solana_team.stablecoins_solana_circulating_supply" in sql
    assert rows == [
        {"date": "2026-01-01", "mint_address": usdc, "token": "USDC", "value": 7.3e9},
        {"date": "2026-01-01", "mint_address": eurc, "token": "EURC", "value": 8e7},
    ]


def test_fetch_dex_volume_by_app_reads_dex_trades_per_project() -> None:
    provider = Dune(api_key="key", poll_interval=0, timeout=5)

    post_resp = MagicMock()
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {"execution_id": "exec-1"}

    status_resp = MagicMock()
    status_resp.raise_for_status = MagicMock()
    status_resp.json.return_value = {"state": "QUERY_STATE_COMPLETED"}

    results_resp = MagicMock()
    results_resp.raise_for_status = MagicMock()
    results_resp.json.return_value = {
        "result": {
            "rows": [
                {"block_date": "2026-01-01", "project": "meteora", "volume_usd": 3.2e8},
                {
                    "block_date": "2026-01-01",
                    "project": "whirlpool",
                    "volume_usd": 1.9e8,
                },
                {"block_date": "2026-01-01", "project": "stabble", "volume_usd": 0},
            ]
        }
    }

    with (
        patch.object(provider._session, "post", return_value=post_resp) as mock_post,
        patch.object(provider._session, "get", side_effect=[status_resp, results_resp]),
    ):
        rows = provider.fetch_dex_volume_by_app("2026-01-01", "2026-01-01")

    sql = mock_post.call_args.kwargs["json"]["sql"]
    assert "dex_solana.trades" in sql
    # Partition column filtered so Dune prunes to the range's months
    assert "block_month BETWEEN DATE_TRUNC('month', DATE '2026-01-01')" in sql
    assert rows == [
        {"date": "2026-01-01", "app_name": "meteora", "value": 3.2e8},
        {"date": "2026-01-01", "app_name": "whirlpool", "value": 1.9e8},
    ]


def test_median_fee_returns_usd_over_all_non_vote_transactions() -> None:
    provider = Dune(api_key="key", poll_interval=0, timeout=5)

    post_resp = MagicMock()
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {"execution_id": "exec-1"}

    status_resp = MagicMock()
    status_resp.raise_for_status = MagicMock()
    status_resp.json.return_value = {"state": "QUERY_STATE_COMPLETED"}

    results_resp = MagicMock()
    results_resp.raise_for_status = MagicMock()
    results_resp.json.return_value = {
        "result": {"rows": [{"block_date": "2026-12-01", "median_fee_usd": 0.000418}]}
    }

    with (
        patch.object(provider._session, "post", return_value=post_resp) as mock_post,
        patch.object(provider._session, "get", side_effect=[status_resp, results_resp]),
    ):
        result = provider.get_metric("overview_median_fee", "2026-12-01", "solana")

    assert result.metric_type == OverviewMetricType.MEDIAN_FEE
    assert result.unit == "USD"
    assert result.value == pytest.approx(0.000418)
    payload = mock_post.call_args.kwargs["json"]
    # solana.transactions is non-vote only; failed transactions are kept
    assert "FROM solana.transactions" in payload["sql"]
    assert "success" not in payload["sql"]
    assert "/ 1e9 * p.price_usd" in payload["sql"]
    assert "FROM prices.day" in payload["sql"]
    assert payload["performance"] == "large"
