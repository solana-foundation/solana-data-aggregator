"""Unit tests for the DefiLlama provider."""

from __future__ import annotations

import datetime
from unittest.mock import MagicMock, patch

import pytest

from metrics.lending import Lending, LendingMetricType
from metrics.perps import Perps, PerpsMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.defillama import DefiLlama

_MOCK_RAW = [
    {
        "date": "1767225600",
        "totalCirculating": {"peggedUSD": 5_000_000_000.0},
    },  # 2026-01-01
]


def _make_mock_resp(payload):
    mock_resp = MagicMock()
    mock_resp.json.return_value = payload
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


def test_get_stablecoin_circulating_supply_returns_stablecoin_metric() -> None:
    provider = DefiLlama()
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=_make_mock_resp(_MOCK_RAW)),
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
    assert mock_factory.call_args.kwargs["value"] == 5_000_000_000.0


def test_get_stablecoin_total_supply_adds_circulating_and_unreleased() -> None:
    provider = DefiLlama()
    raw = [
        {
            "date": "1767225600",
            "totalCirculating": {"peggedUSD": 5_000_000_000.0},
            "totalUnreleased": {"peggedUSD": 1_500_000_000.0},
        },  # 2026-01-01
    ]
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=_make_mock_resp(raw)),
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("stablecoin_total_supply", "2026-01-01", "solana")

    assert result is sentinel_metric
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == StablecoinMetricType.TOTAL_SUPPLY
    )
    assert mock_factory.call_args.kwargs["value"] == 6_500_000_000.0


def test_fetch_rows_total_supply_skips_days_missing_unreleased() -> None:
    provider = DefiLlama()
    raw = [
        {
            "date": "1767225600",
            "totalCirculating": {"peggedUSD": 5_000_000_000.0},
        },  # 2026-01-01, no totalUnreleased
        {
            "date": "1767312000",
            "totalCirculating": {"peggedUSD": 5_100_000_000.0},
            "totalUnreleased": {"peggedUSD": 1_000_000_000.0},
        },  # 2026-01-02
    ]

    with patch.object(provider._session, "get", return_value=_make_mock_resp(raw)):
        rows = provider.fetch_rows(
            "stablecoin_total_supply", "2026-01-01", "2026-01-02"
        )

    assert rows == [{"date": "2026-01-02", "value": 6_100_000_000.0}]


def test_fetch_rows_filters_by_date_range() -> None:
    provider = DefiLlama()
    raw = [
        {
            "date": "1704067200",
            "totalCirculating": {"peggedUSD": 1_000.0},
        },  # 2024-01-01
        {
            "date": "1767225600",
            "totalCirculating": {"peggedUSD": 5_000_000_000.0},
        },  # 2026-01-01
        {
            "date": "1798761600",
            "totalCirculating": {"peggedUSD": 9_000_000_000.0},
        },  # 2027-01-01
    ]

    with patch.object(provider._session, "get", return_value=_make_mock_resp(raw)):
        rows = provider.fetch_rows(
            "stablecoin_circulating_supply", "2025-01-01", "2026-06-01"
        )

    assert len(rows) == 1
    assert rows[0]["date"] == "2026-01-01"
    assert rows[0]["value"] == 5_000_000_000.0


_LENDING_PROTOCOLS = [
    {
        "slug": "kamino-lend",
        "name": "Kamino Lend",
        "category": "Lending",
        "chains": ["Solana"],
    },
    {"slug": "save", "name": "Save", "category": "Lending", "chains": ["Solana"]},
    {"slug": "aave-v3", "category": "Lending", "chains": ["Ethereum"]},
    {"slug": "raydium", "category": "Dexs", "chains": ["Solana"]},
]

_LENDING_DETAILS = {
    "kamino-lend": {
        "chainTvls": {
            "Solana": {
                "tvl": [
                    {
                        "date": 1767139200,
                        "totalLiquidityUSD": 0.0,
                    },  # 2025-12-31, nothing deposited yet
                    {"date": 1767225600, "totalLiquidityUSD": 1_000.0},  # 2026-01-01
                    {"date": 1767312000, "totalLiquidityUSD": 1_100.0},  # 2026-01-02
                    {
                        "date": 1767340000,
                        "totalLiquidityUSD": 9_999.0,
                    },  # 2026-01-02 intraday
                ]
            },
            "Solana-borrowed": {
                "tvl": [
                    {"date": 1767225600, "totalLiquidityUSD": 400.0},
                    {"date": 1767312000, "totalLiquidityUSD": 500.0},
                ]
            },
        }
    },
    "save": {
        "chainTvls": {
            "Solana": {
                "tvl": [
                    {"date": 1767225600, "totalLiquidityUSD": 0.0},
                    {"date": 1767312000, "totalLiquidityUSD": 200.0},
                ]
            },
            "Solana-borrowed": {
                "tvl": [
                    {"date": 1767312000, "totalLiquidityUSD": 50.0},
                ]
            },
        }
    },
}


def _lending_get(url, params=None, timeout=None):
    if url.endswith("/api/protocols"):
        return _make_mock_resp(_LENDING_PROTOCOLS)
    return _make_mock_resp(_LENDING_DETAILS[url.rsplit("/", 1)[-1]])


def test_fetch_rows_lending_aggregates_solana_lending_protocols() -> None:
    provider = DefiLlama()

    with patch.object(provider._session, "get", side_effect=_lending_get) as mock_get:
        deposits = provider.fetch_rows(
            "lending_total_deposits", "2026-01-01", "2026-01-02"
        )
        borrowed = provider.fetch_rows(
            "lending_total_borrowed", "2026-01-01", "2026-01-02"
        )
        utilization = provider.fetch_rows(
            "lending_utilization_rate", "2026-01-01", "2026-01-02"
        )
        count = provider.fetch_rows(
            "lending_protocol_count", "2026-01-01", "2026-01-02"
        )

    # Deposits = TVL + borrowed; the intraday point on 2026-01-02 is ignored
    assert deposits == [
        {"date": "2026-01-01", "value": 1_400.0},
        {"date": "2026-01-02", "value": 1_850.0},
    ]
    assert borrowed == [
        {"date": "2026-01-01", "value": 400.0},
        {"date": "2026-01-02", "value": 550.0},
    ]
    # Utilization = total borrowed / total deposits x 100 (ratio of the sums, not an average of ratios)
    assert [r["date"] for r in utilization] == ["2026-01-01", "2026-01-02"]
    assert utilization[0]["value"] == pytest.approx(400 / 1_400 * 100)
    assert utilization[1]["value"] == pytest.approx(550 / 1_850 * 100)
    assert count == [
        {"date": "2026-01-01", "value": 1.0},
        {"date": "2026-01-02", "value": 2.0},
    ]
    # /api/protocols + one call per Solana lending protocol, shared across metrics
    assert mock_get.call_count == 3


def test_fetch_lending_deposits_by_app_splits_the_total() -> None:
    provider = DefiLlama()

    with patch.object(provider._session, "get", side_effect=_lending_get) as mock_get:
        rows = provider.fetch_lending_deposits_by_app("2025-12-31", "2026-01-02")
        totals = provider.fetch_rows(
            "lending_total_deposits", "2026-01-01", "2026-01-02"
        )

    # TVL + borrowed per protocol; days with zero deposits have no row
    assert rows == [
        {"date": "2026-01-01", "app_name": "Kamino Lend", "value": 1_400.0},
        {"date": "2026-01-02", "app_name": "Kamino Lend", "value": 1_600.0},
        {"date": "2026-01-02", "app_name": "Save", "value": 250.0},
    ]
    assert totals == [
        {"date": "2026-01-01", "value": 1_400.0},
        {"date": "2026-01-02", "value": 1_850.0},
    ]
    # /api/protocols + one call per protocol, shared with the total
    assert mock_get.call_count == 3


def test_fetch_rows_lending_utilization_skips_days_without_deposits() -> None:
    provider = DefiLlama()

    with patch.object(provider._session, "get", side_effect=_lending_get):
        deposits = provider.fetch_rows(
            "lending_total_deposits", "2025-12-31", "2025-12-31"
        )
        utilization = provider.fetch_rows(
            "lending_utilization_rate", "2025-12-31", "2025-12-31"
        )

    assert deposits == [{"date": "2025-12-31", "value": 0.0}]
    assert utilization == []


def test_get_metric_lending_returns_defi_metric() -> None:
    provider = DefiLlama()
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", side_effect=_lending_get),
        patch.object(
            Lending, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("lending_total_deposits", "2026-01-01", "solana")

    assert result is sentinel_metric
    assert (
        mock_factory.call_args.kwargs["metric_type"] == LendingMetricType.TOTAL_DEPOSITS
    )
    assert mock_factory.call_args.kwargs["value"] == 1_400.0


def test_fetch_rows_raises_on_unknown_metric() -> None:
    provider = DefiLlama()
    try:
        provider.fetch_rows("nonexistent_metric", "2026-01-01", "2026-01-31")
        assert False, "Expected ValueError"
    except ValueError as exc:
        assert "nonexistent_metric" in str(exc)


# protocol-breakdown chart: [timestamp, {protocol name: value}] per day
_PERPS_BREAKDOWN = [
    [
        1791590400,  # 2026-10-10
        {
            "Jupiter Perpetual Exchange": 65.0,
            "Phoenix Perp": 15.0,
            # GMX Solana not launched yet, so no entry
            "Velocity": 999.0,  # not one of our venues, ignored
        },
    ],
    [
        1791676800,  # 2026-10-11
        {
            "Jupiter Perpetual Exchange": 100.0,
            "Phoenix Perp": 0.0,
            "GMX Solana": 40.0,
            "Velocity": 999.0,
        },
    ],
]


def test_fetch_rows_perps_volume_sums_configured_venues() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_PERPS_BREAKDOWN)
    ) as mock_get:
        rows = provider.fetch_rows("perps_trading_volume", "2026-10-10", "2026-10-11")

    assert rows == [
        {"date": "2026-10-10", "value": 80.0},
        {"date": "2026-10-11", "value": 140.0},
    ]
    assert mock_get.call_args.args[0].endswith(
        "/api/v2/chart/derivatives/chain/solana/protocol-breakdown"
    )


def test_fetch_rows_perps_open_interest_single_sided_reads_open_interest_breakdown() -> (
    None
):
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_PERPS_BREAKDOWN)
    ) as mock_get:
        rows = provider.fetch_rows(
            "perps_open_interest_single_sided", "2026-10-11", "2026-10-11"
        )

    assert rows == [{"date": "2026-10-11", "value": 140.0}]
    assert mock_get.call_args.args[0].endswith(
        "/api/v2/chart/open-interest/chain/solana/protocol-breakdown"
    )


def test_fetch_rows_perps_venue_count_counts_venues_with_volume() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_PERPS_BREAKDOWN)
    ):
        rows = provider.fetch_rows("perps_venue_count", "2026-10-10", "2026-10-11")

    # Oct 10: Jupiter + Phoenix; Oct 11: Jupiter + GMX Solana (Phoenix at 0)
    assert rows == [
        {"date": "2026-10-10", "value": 2.0},
        {"date": "2026-10-11", "value": 2.0},
    ]


def test_get_metric_perps_returns_perps_metric() -> None:
    provider = DefiLlama()
    sentinel_metric = object()

    with (
        patch.object(
            provider._session, "get", return_value=_make_mock_resp(_PERPS_BREAKDOWN)
        ),
        patch.object(
            Perps, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("perps_trading_volume", "2026-10-11", "solana")

    assert result is sentinel_metric
    assert (
        mock_factory.call_args.kwargs["metric_type"] == PerpsMetricType.TRADING_VOLUME
    )
    assert mock_factory.call_args.kwargs["value"] == 140.0


def test_get_metric_open_interest_is_single_sided() -> None:
    """DefiLlama's open interest counts one side of each position, so it is
    its own metric, not a provider of the double-sided Total Open Interest."""
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_PERPS_BREAKDOWN)
    ):
        result = provider.get_metric(
            "perps_open_interest_single_sided", "2026-10-11", "solana"
        )

    assert result.metric_type == PerpsMetricType.OPEN_INTEREST_SINGLE_SIDED
    assert result.name == "Total OI (Single-Sided)"
    assert result.value == 140.0
    assert "perps_open_interest" not in DefiLlama.METRIC_MAP


def _fake_coins_chart(url, params=None, timeout=None):
    """Stand-in for /coins/chart: one noon-UTC price per day, `span` points from `start`."""
    # The real API rejects more than 500 points per request.
    assert params["span"] <= 500
    prices = [
        {"timestamp": params["start"] + day * 86_400, "price": 100.0 + day}
        for day in range(params["span"])
    ]
    return _make_mock_resp({"coins": {"coingecko:solana": {"prices": prices}}})


def test_fetch_rows_sol_price_short_range_is_one_request() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", side_effect=_fake_coins_chart
    ) as mock_get:
        rows = provider.fetch_rows("overview_sol_price", "2026-01-01", "2026-01-03")

    assert mock_get.call_count == 1
    assert mock_get.call_args.kwargs["params"]["span"] == 4
    assert [row["date"] for row in rows] == ["2026-01-01", "2026-01-02", "2026-01-03"]


def test_fetch_rows_sol_price_range_longer_than_one_request() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", side_effect=_fake_coins_chart
    ) as mock_get:
        rows = provider.fetch_rows("overview_sol_price", "2024-01-01", "2025-12-31")

    # Every day comes back exactly once, in order.
    dates = [row["date"] for row in rows]
    assert len(dates) == 731
    assert len(set(dates)) == 731
    assert dates[0] == "2024-01-01"
    assert dates[-1] == "2025-12-31"
    assert dates == sorted(dates)
    # 731 days at up to 364 days per request need three requests.
    assert mock_get.call_count == 3


def _llama_asset(symbol, gecko_id, peg, solana_amount, price=None) -> dict:
    return {
        "symbol": symbol,
        "gecko_id": gecko_id,
        "pegType": peg,
        "price": price,
        "chainCirculating": (
            {"Solana": {"current": {peg: solana_amount}}}
            if solana_amount is not None
            else {}
        ),
    }


def test_fetch_stablecoin_supply_by_token_prices_and_matches_mints() -> None:
    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    eurc = "HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr"
    newusd = "NewUSD1111111111111111111111111111111111111"
    xchf = "XCHF11111111111111111111111111111111111111"
    provider = DefiLlama(api_key="")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    assets = {
        "peggedAssets": [
            _llama_asset("USDC", "usd-coin", "peggedUSD", 1000, price=1.0),
            _llama_asset("EURC", "euro-coin", "peggedEUR", 100, price=1.1),
            _llama_asset("NEWUSD", "new-usd", "peggedUSD", 3),  # no price, USD peg
            # Dropped, like Allium and Dune rows without a mint or a USD value:
            _llama_asset("XEUR", None, "peggedEUR", 5, price=1.1),  # no mint
            _llama_asset("XCHF", "x-chf", "peggedCHF", 7),  # no price, not USD
            _llama_asset("GONE", "gone", "peggedUSD", 0, price=1.0),  # zero on Solana
            _llama_asset("ETHONLY", "eth-only", "peggedUSD", None, price=1.0),
        ]
    }
    coingecko = [
        {"id": "usd-coin", "platforms": {"solana": usdc, "ethereum": "0xa0b8"}},
        {"id": "euro-coin", "platforms": {"solana": eurc}},
        {"id": "new-usd", "platforms": {"solana": newusd}},
        {"id": "x-chf", "platforms": {"solana": xchf}},
        {"id": "eth-only", "platforms": {"ethereum": "0xdead"}},
    ]
    with patch.object(
        provider._session,
        "get",
        side_effect=[_make_mock_resp(assets), _make_mock_resp(coingecko)],
    ):
        rows = provider.fetch_stablecoin_supply_by_token("2000-01-01", "2999-12-31")

    by_token = {r["token"]: r for r in rows}
    assert set(by_token) == {"USDC", "EURC", "NEWUSD"}
    assert all(r["date"] == today for r in rows)
    assert by_token["USDC"] == {
        "date": today,
        "mint_address": usdc,
        "token": "USDC",
        "value": 1000.0,
    }
    assert by_token["EURC"]["mint_address"] == eurc
    assert by_token["EURC"]["value"] == pytest.approx(110.0)
    assert by_token["NEWUSD"]["mint_address"] == newusd
    assert by_token["NEWUSD"]["value"] == 3.0


def test_fetch_stablecoin_supply_by_token_is_empty_outside_today() -> None:
    provider = DefiLlama(api_key="")
    with patch.object(provider._session, "get") as mock_get:
        rows = provider.fetch_stablecoin_supply_by_token("2020-01-01", "2020-01-02")
    assert rows == []
    mock_get.assert_not_called()


_STABLECOINS_RAW = {
    "peggedAssets": [
        {  # USD stablecoin on Solana: counted
            "pegType": "peggedUSD",
            "chainCirculating": {"Solana": {"current": {"peggedUSD": 1_000.0}}},
        },
        {  # USD stablecoin with nothing on Solana: not counted
            "pegType": "peggedUSD",
            "chainCirculating": {"Solana": {"current": {"peggedUSD": 0}}},
        },
        {  # Not USD-pegged: not counted
            "pegType": "peggedEUR",
            "chainCirculating": {"Solana": {"current": {"peggedEUR": 500.0}}},
        },
    ]
}


def test_fetch_rows_stablecoin_count_is_a_snapshot_for_today() -> None:
    provider = DefiLlama()

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-11-18"),
        patch.object(
            provider._session, "get", return_value=_make_mock_resp(_STABLECOINS_RAW)
        ),
    ):
        rows = provider.fetch_rows("stablecoin_count", "2026-11-12", "2026-11-18")

    assert rows == [{"date": "2026-11-18", "value": 1.0}]


def test_fetch_rows_stablecoin_count_returns_nothing_for_past_ranges() -> None:
    # The API only has current amounts, so a backfill must not get today's count.
    provider = DefiLlama()

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-11-18"),
        patch.object(
            provider._session, "get", return_value=_make_mock_resp(_STABLECOINS_RAW)
        ) as mock_get,
    ):
        rows = provider.fetch_rows("stablecoin_count", "2025-01-01", "2025-01-31")

    assert rows == []
    mock_get.assert_not_called()


def test_get_metric_stablecoin_count_for_past_date_is_none() -> None:
    provider = DefiLlama()

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-11-18"),
        patch.object(
            provider._session, "get", return_value=_make_mock_resp(_STABLECOINS_RAW)
        ),
    ):
        result = provider.get_metric("stablecoin_count", "2025-01-01", "solana")

    assert result is None


def test_fetch_dex_volume_by_app_flattens_protocol_breakdown() -> None:
    provider = DefiLlama(api_key="")
    day1 = int(datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp())
    day2 = day1 + 86400
    day0 = day1 - 86400
    chart = [
        [day0, {"Raydium AMM": 9.0}],  # before range
        [day1, {"Raydium AMM": 3e8, "Orca": 2e8, "Saber": 0, "Old DEX": None}],
        [day2, {"Raydium AMM": 2.5e8}],
    ]
    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(chart)
    ) as mock_get:
        rows = provider.fetch_dex_volume_by_app("2026-01-01", "2026-01-02")

    assert mock_get.call_args.args[0].endswith(
        "/api/v2/chart/dexs/chain/solana/protocol-breakdown"
    )
    assert rows == [
        {"date": "2026-01-01", "app_name": "Raydium AMM", "value": 3e8},
        {"date": "2026-01-01", "app_name": "Orca", "value": 2e8},
        {"date": "2026-01-02", "app_name": "Raydium AMM", "value": 2.5e8},
    ]


def test_fetch_dex_volume_by_app_reads_chart_key() -> None:
    provider = DefiLlama(api_key="")
    day1 = int(datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp())
    payload = {"chart": [[day1, {"Orca": 2e8}]]}
    with patch.object(provider._session, "get", return_value=_make_mock_resp(payload)):
        rows = provider.fetch_dex_volume_by_app("2026-01-01", "2026-01-01")
    assert rows == [{"date": "2026-01-01", "app_name": "Orca", "value": 2e8}]


def test_fetch_dex_volume_by_app_stops_at_yesterday() -> None:
    provider = DefiLlama(api_key="")
    chart = [
        [1796083200, {"Orca": 2e8}],  # 2026-12-01
        [1796169600, {"Orca": 1.9e8}],  # 2026-12-02, still in progress
    ]
    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-02"),
        patch.object(provider._session, "get", return_value=_make_mock_resp(chart)),
    ):
        rows = provider.fetch_dex_volume_by_app("2026-12-01", "2026-12-02")
    assert rows == [{"date": "2026-12-01", "app_name": "Orca", "value": 2e8}]


_PERPS_VOLUME_BREAKDOWN = [
    [1795996800, {"Jupiter Perpetual Exchange": 9.0}],  # 2026-11-30
    [
        1796083200,  # 2026-12-01
        {
            "Jupiter Perpetual Exchange": 3e8,
            "Phoenix Perp": 5e7,
            "GMX Solana": 0,
            "Pacifica": 7e8,  # not in PERP_VENUES
        },
    ],
    [
        1796169600,  # 2026-12-02
        {"Jupiter Perpetual Exchange": 2e8, "Phoenix Perp": None, "GMX Solana": 1e6},
    ],
]


def test_fetch_perps_volume_by_app_keeps_perp_venues_and_matches_total() -> None:
    provider = DefiLlama(api_key="")
    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-03"),
        patch.object(
            provider._session,
            "get",
            return_value=_make_mock_resp(_PERPS_VOLUME_BREAKDOWN),
        ) as mock_get,
    ):
        rows = provider.fetch_perps_volume_by_app("2026-12-01", "2026-12-02")
        totals = provider.fetch_rows("perps_trading_volume", "2026-12-01", "2026-12-02")

    assert (
        mock_get.call_args_list[0]
        .args[0]
        .endswith("/api/v2/chart/derivatives/chain/solana/protocol-breakdown")
    )
    assert rows == [
        {"date": "2026-12-01", "app_name": "Jupiter Perpetual Exchange", "value": 3e8},
        {"date": "2026-12-01", "app_name": "Phoenix Perp", "value": 5e7},
        {"date": "2026-12-02", "app_name": "Jupiter Perpetual Exchange", "value": 2e8},
        {"date": "2026-12-02", "app_name": "GMX Solana", "value": 1e6},
    ]
    assert totals == [
        {"date": "2026-12-01", "value": 3.5e8},
        {"date": "2026-12-02", "value": 2.01e8},
    ]


def test_fetch_perps_volume_by_app_stops_at_yesterday() -> None:
    provider = DefiLlama(api_key="")
    payload = {"chart": _PERPS_VOLUME_BREAKDOWN}
    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-02"),
        patch.object(provider._session, "get", return_value=_make_mock_resp(payload)),
    ):
        rows = provider.fetch_perps_volume_by_app("2026-12-01", "2026-12-02")
    assert {r["date"] for r in rows} == {"2026-12-01"}


# DEX volume chart: [timestamp, value] per day. 2026-12-02 is "today" in these tests.
_DEX_VOLUME_TO_TODAY = [
    [1795996800, 1_100.0],  # 2026-11-30
    [1796083200, 1_200.0],  # 2026-12-01
    [1796169600, 1_190.0],  # 2026-12-02, still in progress
]


def test_fetch_rows_dex_volume_stops_at_yesterday() -> None:
    # Today's row repeats yesterday's value for many protocols until it updates.
    provider = DefiLlama()

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-02"),
        patch.object(
            provider._session,
            "get",
            return_value=_make_mock_resp(_DEX_VOLUME_TO_TODAY),
        ),
    ):
        rows = provider.fetch_rows("defi_dex_volume", "2026-11-30", "2026-12-02")

    assert rows == [
        {"date": "2026-11-30", "value": 1_100.0},
        {"date": "2026-12-01", "value": 1_200.0},
    ]


@pytest.mark.parametrize(
    "metric",
    [
        "defi_dex_volume",
        "defi_dex_count",
        "overview_app_revenue",
        "perps_trading_volume",
        "perps_open_interest_single_sided",
        "perps_venue_count",
    ],
)
def test_fetch_rows_daily_metrics_return_nothing_for_today(metric: str) -> None:
    provider = DefiLlama()

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-02"),
        patch.object(provider._session, "get") as mock_get,
    ):
        rows = provider.fetch_rows(metric, "2026-12-02", "2026-12-02")

    assert rows == []
    mock_get.assert_not_called()


def test_fetch_rows_stablecoin_supply_keeps_today() -> None:
    # Supply is a balance, not a daily total, so today's row is kept.
    provider = DefiLlama()
    raw = [
        {
            "date": "1796169600",
            "totalCirculating": {"peggedUSD": 12_000_000_000.0},
        },  # 2026-12-02
    ]

    with (
        patch.object(DefiLlama, "_utc_today", return_value="2026-12-02"),
        patch.object(provider._session, "get", return_value=_make_mock_resp(raw)),
    ):
        rows = provider.fetch_rows(
            "stablecoin_circulating_supply", "2026-12-02", "2026-12-02"
        )

    assert rows == [{"date": "2026-12-02", "value": 12_000_000_000.0}]


# RWA chain chart: one point per day with DefiLlama's three RWA totals.
_RWA_CHAIN_CHART = [
    {
        "timestamp": 1796083200,
        "onChainMcap": 3_400_000_000.0,
        "activeAum": 2_950_000_000.0,
        "defiActiveTvl": 660_000_000.0,
    },  # 2026-12-01
    {
        "timestamp": 1796169600,
        "onChainMcap": None,
        "activeAum": 2_960_000_000.0,
        "defiActiveTvl": 665_000_000.0,
    },  # 2026-12-02
    {
        "timestamp": 1796256000,
        "onChainMcap": 3_410_000_000.0,
        "activeAum": 2_970_000_000.0,
        "defiActiveTvl": 669_000_000.0,
    },  # 2026-12-03
]


def test_fetch_rows_rwa_total_value_reads_onchain_aum() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_RWA_CHAIN_CHART)
    ) as mock_get:
        rows = provider.fetch_rows("rwa_total_value", "2026-12-01", "2026-12-03")

    assert mock_get.call_args.args[0] == (
        "https://pro-api.llama.fi/rwa/chart/chain/Solana"
    )
    # 2026-12-02 has no Onchain AUM, so it is skipped rather than read as 0
    assert rows == [
        {"date": "2026-12-01", "value": 3_400_000_000.0},
        {"date": "2026-12-03", "value": 3_410_000_000.0},
    ]


def test_get_metric_rwa_total_value_returns_rwa_metric() -> None:
    provider = DefiLlama()

    with patch.object(
        provider._session, "get", return_value=_make_mock_resp(_RWA_CHAIN_CHART)
    ):
        result = provider.get_metric("rwa_total_value", "2026-12-03", "solana")

    assert isinstance(result, Rwa)
    assert result.metric_type == RwaMetricType.TOTAL_VALUE
    assert result.value == 3_410_000_000.0
