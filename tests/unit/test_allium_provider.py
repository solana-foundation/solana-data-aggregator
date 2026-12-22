"""Unit tests for the Allium provider."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from metrics.defi import DefiMetricType
from metrics.overview import OverviewMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.allium import EXCLUDED_STABLECOIN_MINTS_SQL, Allium

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def provider() -> Allium:
    return Allium(api_key="test-allium-key-12345")


def _mock_two_step(rows: list) -> list:
    """Return side_effect list for the two-step create+run API flow."""
    create_resp = MagicMock()
    create_resp.json.return_value = {"query_id": "test-query-id"}
    create_resp.raise_for_status = MagicMock()

    run_resp = MagicMock()
    run_resp.json.return_value = {"data": rows}
    run_resp.raise_for_status = MagicMock()

    return [create_resp, run_resp]


# ---------------------------------------------------------------------------
# Allium — constructor
# ---------------------------------------------------------------------------


class TestAlliumInit:
    def test_raises_without_api_key(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            with pytest.raises(ValueError, match="API key is required"):
                Allium()

    def test_reads_key_from_env(self) -> None:
        with patch.dict("os.environ", {"ALLIUM_API_KEY": "from-env"}):
            prov = Allium()
            assert prov.api_key == "from-env"

    def test_explicit_key_overrides_env(self) -> None:
        with patch.dict("os.environ", {"ALLIUM_API_KEY": "from-env"}):
            prov = Allium(api_key="explicit")
            assert prov.api_key == "explicit"


# ---------------------------------------------------------------------------
# Allium — properties
# ---------------------------------------------------------------------------


class TestAlliumProperties:
    def test_provider_name(self, provider: Allium) -> None:
        assert provider.provider_name == "Allium"

    def test_base_url(self, provider: Allium) -> None:
        assert provider.base_url == "https://api.allium.so/api/v1"


# ---------------------------------------------------------------------------
# Allium — _post (API key injection)
# ---------------------------------------------------------------------------


class TestAlliumPost:
    def test_injects_api_key_as_header(self, provider: Allium) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"data": []}
        mock_resp.raise_for_status = MagicMock()

        with patch.object(
            provider._session, "post", return_value=mock_resp
        ) as mock_post:
            provider._post("/explorer/queries", payload={"title": "test"})

        call_kwargs = mock_post.call_args
        assert call_kwargs[1]["headers"]["X-API-Key"] == "test-allium-key-12345"
        assert "api.allium.so" in call_kwargs[0][0]


# ---------------------------------------------------------------------------
# Allium — get_metric (stablecoin_total_supply)
# ---------------------------------------------------------------------------


class TestGetMetricTotalSupply:
    def test_returns_stablecoin_metric(self, provider: Allium) -> None:
        rows = [{"date": "2026-01-01", "usd": 5_000_000_000.0}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(
                Stablecoin, "from_metric_type", return_value=sentinel_metric
            ) as mock_factory,
        ):
            result = provider.get_metric(
                "stablecoin_total_supply", "2026-01-01", "solana"
            )

        assert result is sentinel_metric
        mock_factory.assert_called_once()
        assert (
            mock_factory.call_args.kwargs["metric_type"]
            == StablecoinMetricType.TOTAL_SUPPLY
        )
        assert mock_factory.call_args.kwargs["value"] == 5_000_000_000.0

    def test_returns_none_on_empty_data(self, provider: Allium) -> None:
        with patch.object(provider._session, "post", side_effect=_mock_two_step([])):
            result = provider.get_metric(
                "stablecoin_total_supply", "2026-01-01", "solana"
            )

        assert result is None

    def test_returns_none_when_value_is_null(self, provider: Allium) -> None:
        rows = [{"date": "2026-01-01", "usd": None}]

        with patch.object(provider._session, "post", side_effect=_mock_two_step(rows)):
            result = provider.get_metric(
                "stablecoin_total_supply", "2026-01-01", "solana"
            )

        assert result is None


# ---------------------------------------------------------------------------
# Allium — get_metric (stablecoin_circulating_supply)
# ---------------------------------------------------------------------------


class TestGetMetricCirculatingSupply:
    def test_returns_stablecoin_metric(self, provider: Allium) -> None:
        rows = [{"date": "2026-01-01", "usd": 4_600_000_000.0}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(
                Stablecoin, "from_metric_type", return_value=sentinel_metric
            ) as mock_factory,
        ):
            result = provider.get_metric(
                "stablecoin_circulating_supply", "2026-01-01", "solana"
            )

        assert result is sentinel_metric
        mock_factory.assert_called_once()
        assert (
            mock_factory.call_args.kwargs["metric_type"]
            == StablecoinMetricType.CIRCULATING_SUPPLY
        )
        assert mock_factory.call_args.kwargs["value"] == 4_600_000_000.0


# ---------------------------------------------------------------------------
# Allium — get_metric (stablecoin_transfer_volume)
# ---------------------------------------------------------------------------


class TestGetMetricTransferVolume:
    def test_returns_stablecoin_metric(self, provider: Allium) -> None:
        rows = [{"day": "2026-01-01", "volume_usd": 1_200_000_000.0}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(
                Stablecoin, "from_metric_type", return_value=sentinel_metric
            ) as mock_factory,
        ):
            result = provider.get_metric(
                "stablecoin_transfer_volume", "2026-01-01", "solana"
            )

        assert result is sentinel_metric
        mock_factory.assert_called_once()
        assert (
            mock_factory.call_args.kwargs["metric_type"]
            == StablecoinMetricType.TRANSFER_VOLUME
        )


# ---------------------------------------------------------------------------
# Allium — get_metric (stablecoin_transfer_count)
# ---------------------------------------------------------------------------


class TestGetMetricTransferCount:
    def test_returns_stablecoin_metric(self, provider: Allium) -> None:
        rows = [{"day": "2026-01-01", "transfer_count": 450_000}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(
                Stablecoin, "from_metric_type", return_value=sentinel_metric
            ) as mock_factory,
        ):
            result = provider.get_metric(
                "stablecoin_transfer_count", "2026-01-01", "solana"
            )

        assert result is sentinel_metric
        assert (
            mock_factory.call_args.kwargs["metric_type"]
            == StablecoinMetricType.TRANSFER_COUNT
        )


# ---------------------------------------------------------------------------
# Allium — get_metric (stablecoin_active_addresses)
# ---------------------------------------------------------------------------


class TestGetMetricActiveAddresses:
    def test_returns_stablecoin_metric(self, provider: Allium) -> None:
        rows = [{"day": "2026-01-01", "active_addresses": 85_000}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(
                Stablecoin, "from_metric_type", return_value=sentinel_metric
            ) as mock_factory,
        ):
            result = provider.get_metric(
                "stablecoin_active_addresses", "2026-01-01", "solana"
            )

        assert result is sentinel_metric
        assert (
            mock_factory.call_args.kwargs["metric_type"]
            == StablecoinMetricType.ACTIVE_ADDRESSES
        )


# ---------------------------------------------------------------------------
# Allium — stablecoin transfer metrics query the current transfers table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "metric",
    [
        "stablecoin_transfer_volume",
        "stablecoin_transfer_count",
        "stablecoin_active_addresses",
    ],
)
def test_transfer_metrics_use_stablecoins_transfers(
    provider: Allium, metric: str
) -> None:
    # solana.assets.stablecoin_transfers was deleted by Allium on 2026-12-01.
    with patch.object(provider, "_run_sql", return_value=[]) as run_sql:
        provider.get_metric(metric, "2026-01-01", "solana")

    sql = run_sql.call_args.args[0]
    assert "FROM solana.stablecoins.transfers" in sql
    assert "solana.assets.stablecoin_transfers" not in sql


# ---------------------------------------------------------------------------
# Allium — date matching
# ---------------------------------------------------------------------------


class TestDateMatching:
    def test_skips_rows_with_wrong_date(self, provider: Allium) -> None:
        rows = [{"day": "2025-12-31", "total_supply_usd": 4_000_000_000.0}]

        with patch.object(provider._session, "post", side_effect=_mock_two_step(rows)):
            result = provider.get_metric(
                "stablecoin_total_supply", "2026-01-01", "solana"
            )

        assert result is None

    def test_handles_timestamp_date_field(self, provider: Allium) -> None:
        """Date field may contain a full timestamp; provider should truncate to date."""
        rows = [{"date": "2026-01-01T00:00:00Z", "usd": 5_000_000_000.0}]
        sentinel_metric = object()

        with (
            patch.object(provider._session, "post", side_effect=_mock_two_step(rows)),
            patch.object(Stablecoin, "from_metric_type", return_value=sentinel_metric),
        ):
            result = provider.get_metric(
                "stablecoin_total_supply", "2026-01-01", "solana"
            )

        assert result is sentinel_metric


# ---------------------------------------------------------------------------
# Allium — fetch_stablecoin_supply_by_token
# ---------------------------------------------------------------------------

_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"


@pytest.mark.parametrize(
    "metric",
    [
        "stablecoin_total_supply",
        "stablecoin_circulating_supply",
        "stablecoin_transfer_volume",
        "stablecoin_transfer_count",
        "stablecoin_active_addresses",
        "stablecoin_count",
    ],
)
def test_stablecoin_queries_exclude_derivatives(provider: Allium, metric: str) -> None:
    """Vault shares, lending receipts and yield-bearing tokens (e.g. sUSDe,
    USDKY) are left out of every stablecoin metric."""
    with patch.object(provider, "_run_sql", return_value=[]) as run_sql:
        provider.fetch_rows(metric, "2026-01-01", "2026-01-02")

    sql = run_sql.call_args.args[0]
    assert "{excluded_mints}" not in sql
    assert f"NOT IN {EXCLUDED_STABLECOIN_MINTS_SQL}" in sql
    for trait in ("vault_share", "lending_receipt", "yield_bearing"):
        assert f"ARRAY_CONTAINS('{trait}'::VARIANT, c.stablecoin_traits)" in sql


class TestFetchStablecoinSupplyByToken:
    def test_groups_per_token_in_monthly_chunks(self, provider: Allium) -> None:
        january = [
            {
                "date": "2026-01-31",
                "token_address": _USDC,
                "token_symbol": "USDC",
                "usd": 7e9,
            },
        ]
        february = [
            {
                "date": "2026-02-01",
                "token_address": _USDT,
                "token_symbol": "usdt",
                "usd": 2e9,
            },
        ]
        with patch.object(
            provider, "_run_sql", side_effect=[january, february]
        ) as run_sql:
            rows = provider.fetch_stablecoin_supply_by_token("2026-01-31", "2026-02-01")

        # One query per month, each limited to that month's part of the range
        first_sql, second_sql = (call.args[0] for call in run_sql.call_args_list)
        assert "solana.stablecoins.supply_distribution_daily" in first_sql
        assert "GROUP BY date, token_address" in first_sql
        assert f"token_address NOT IN {EXCLUDED_STABLECOIN_MINTS_SQL}" in first_sql
        assert "DATE '2026-01-31'" in first_sql
        assert "DATE '2026-02-01'" in second_sql
        assert rows == [
            {
                "date": "2026-01-31",
                "mint_address": _USDC,
                "token": "USDC",
                "value": 7e9,
            },
            {
                "date": "2026-02-01",
                "mint_address": _USDT,
                "token": "USDT",
                "value": 2e9,
            },
        ]


# ---------------------------------------------------------------------------
# Allium — fetch_lending_deposits_by_app
# ---------------------------------------------------------------------------


class TestFetchLendingDepositsByApp:
    def test_groups_per_project_in_monthly_chunks(self, provider: Allium) -> None:
        january = [
            {"activity_date": "2026-01-31", "project": "kamino", "deposits_usd": 2e9},
            {"activity_date": "2026-01-31", "project": "save", "deposits_usd": None},
        ]
        february = [
            {"activity_date": "2026-02-01", "project": "jupiter", "deposits_usd": 1e9},
        ]
        with patch.object(
            provider, "_run_sql", side_effect=[january, february]
        ) as run_sql:
            rows = provider.fetch_lending_deposits_by_app("2026-01-31", "2026-02-01")

        first_sql, second_sql = (call.args[0] for call in run_sql.call_args_list)
        # Same source and column as lending_total_deposits
        assert "crosschain.metrics.lending_overview" in first_sql
        assert "SUM(supplied_amount_usd)" in first_sql
        assert "chain = 'solana'" in first_sql
        assert "'2026-01-31'" in first_sql
        assert "'2026-02-01'" in second_sql
        assert rows == [
            {"date": "2026-01-31", "app_name": "kamino", "value": 2e9},
            {"date": "2026-02-01", "app_name": "jupiter", "value": 1e9},
        ]


# ---------------------------------------------------------------------------
# Allium — fetch_dex_volume_by_app
# ---------------------------------------------------------------------------


class TestFetchDexVolumeByApp:
    def test_groups_per_project_in_monthly_chunks(self, provider: Allium) -> None:
        january = [
            {"date": "2026-01-31", "project": "pumpswap", "volume_usd": 4e8},
            {"date": "2026-01-31", "project": "orca", "volume_usd": None},
        ]
        february = [
            {"date": "2026-02-01", "project": "raydium", "volume_usd": 3e8},
        ]
        with patch.object(
            provider, "_run_sql", side_effect=[january, february]
        ) as run_sql:
            rows = provider.fetch_dex_volume_by_app("2026-01-31", "2026-02-01")

        # One query per month, each limited to that month's part of the range
        first_sql, second_sql = (call.args[0] for call in run_sql.call_args_list)
        assert "solana.dex.trades_enriched" in first_sql
        assert "SUM(usd_amount_adjusted)" in first_sql
        assert "'2026-01-31'" in first_sql
        assert "'2026-02-01'" in second_sql
        assert rows == [
            {"date": "2026-01-31", "app_name": "pumpswap", "value": 4e8},
            {"date": "2026-02-01", "app_name": "raydium", "value": 3e8},
        ]


# ---------------------------------------------------------------------------
# Allium — median fee
# ---------------------------------------------------------------------------


class TestMedianFee:
    def test_reads_metrics_overview_in_one_query(self, provider: Allium) -> None:
        rows = [
            {"activity_date": "2026-11-30", "median_transaction_fees_usd": 0.000422},
            {"activity_date": "2026-12-01", "median_transaction_fees_usd": 0.000436},
        ]

        with patch.object(
            provider._session, "post", side_effect=_mock_two_step(rows)
        ) as mock_post:
            result = provider.fetch_rows(
                "overview_median_fee", "2026-11-30", "2026-12-01"
            )

        assert result == [
            {"date": "2026-11-30", "value": 0.000422},
            {"date": "2026-12-01", "value": 0.000436},
        ]
        assert mock_post.call_count == 2
        sql = mock_post.call_args_list[0].kwargs["json"]["config"]["sql"]
        assert "solana.metrics.overview" in sql
        assert "median_transaction_fees_usd" in sql
        assert "solana.raw" not in sql
        assert "'2026-11-30'" in sql

    def test_get_metric_returns_median_fee_overview(self, provider: Allium) -> None:
        rows = [
            {"activity_date": "2026-12-01", "median_transaction_fees_usd": 0.000436}
        ]

        with patch.object(provider._session, "post", side_effect=_mock_two_step(rows)):
            result = provider.get_metric("overview_median_fee", "2026-12-01", "solana")

        assert result.metric_type == OverviewMetricType.MEDIAN_FEE
        assert result.value == pytest.approx(0.000436)
        assert result.unit == "USD"


class TestUnfilteredDexVolume:
    def test_reads_raw_volume_from_metrics_overview(self, provider: Allium) -> None:
        rows = [
            {"activity_date": "2026-12-08", "dex_volume_usd": 2_989_345_154.9},
            {"activity_date": "2026-12-09", "dex_volume_usd": 3_075_863_815.1},
        ]

        with patch.object(
            provider._session, "post", side_effect=_mock_two_step(rows)
        ) as mock_post:
            result = provider.fetch_rows(
                "defi_dex_volume_unfiltered", "2026-12-08", "2026-12-09"
            )

        assert result == [
            {"date": "2026-12-08", "value": pytest.approx(2_989_345_154.9)},
            {"date": "2026-12-09", "value": pytest.approx(3_075_863_815.1)},
        ]
        sql = mock_post.call_args_list[0].kwargs["json"]["config"]["sql"]
        assert "solana.metrics.overview" in sql
        assert "dex_volume_usd\n" in sql
        assert "dex_volume_usd_adjusted" not in sql

    def test_get_metric_returns_unfiltered_dex_volume(self, provider: Allium) -> None:
        rows = [{"activity_date": "2026-12-08", "dex_volume_usd": 2_989_345_154.9}]

        with patch.object(provider._session, "post", side_effect=_mock_two_step(rows)):
            result = provider.get_metric(
                "defi_dex_volume_unfiltered", "2026-12-08", "solana"
            )

        assert result.metric_type == DefiMetricType.DEX_VOLUME_UNFILTERED
        assert result.name == "Unfiltered DEX Volume"
        assert result.unit == "USD"


# ---------------------------------------------------------------------------
# Allium — RWA metrics (rwa.metrics.overview_daily)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metric", "column", "metric_type"),
    [
        ("rwa_total_value", "market_cap_usd", RwaMetricType.TOTAL_VALUE),
        ("rwa_holders", "holders", RwaMetricType.HOLDERS),
        ("rwa_transfer_volume", "transfers_usd", RwaMetricType.TRANSFER_VOLUME),
    ],
)
def test_rwa_metric_sums_one_column_for_solana(
    provider: Allium, metric: str, column: str, metric_type: RwaMetricType
) -> None:
    rows = [{"date": "2026-12-06", "value": 1_234.0}]

    with patch.object(
        provider._session, "post", side_effect=_mock_two_step(rows)
    ) as mock_post:
        result = provider.get_metric(metric, "2026-12-06", "solana")

    sql = mock_post.call_args_list[0].kwargs["json"]["config"]["sql"]
    assert "FROM rwa.metrics.overview_daily" in sql
    assert "chain = 'solana'" in sql
    assert f"SUM({column}) AS value" in sql
    assert "date >= DATE '2026-12-06'" in sql
    assert "DATEADD('day', 1, DATE '2026-12-06')" in sql

    assert isinstance(result, Rwa)
    assert result.metric_type == metric_type
    assert result.value == 1_234.0
