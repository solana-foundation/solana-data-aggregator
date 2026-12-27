"""Unit tests for the Blockworks provider."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from metrics.lending import Lending, LendingMetricType
from metrics.perps import Perps, PerpsMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.blockworks import SOLANA_NETWORK_ID, Blockworks


def _mock_response(body: dict) -> MagicMock:
    mock_resp = MagicMock()
    mock_resp.json.return_value = body
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


def _supply_response(points: list) -> MagicMock:
    """stablecoins-by-chain response. The API lists fields in its own (catalog)
    order, not the requested one, so circulating comes last here on purpose."""
    return _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": "balanceProtocolOwnedUSD", "time": False},
                    {"field": "balanceBridgeUSD", "time": False},
                    {"field": "circulatingSupplyUSD", "time": False},
                ],
                "points": points,
            },
        }
    )


def test_get_stablecoin_total_supply_sums_circulating_unissued_and_bridge() -> None:
    provider = Blockworks(api_key="key")
    # 2026-01-01T00:00:00Z: protocol-owned 1.5B, bridge 0.25B, circulating 15B
    mock_resp = _supply_response(
        [[1767225600, 1_500_000_000.0, 250_000_000.0, 15_000_000_000.0]]
    )
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=mock_resp) as mock_get,
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("stablecoin_total_supply", "2026-01-01", "solana")

    assert result is sentinel_metric
    assert mock_get.call_args.args[0] == (
        "https://api.blockworks.com/query/timeseries/stablecoins-by-chain/1d/solana"
    )
    assert mock_get.call_args.kwargs["headers"] == {"X-Blockworks-API-Key": "key"}
    # `end` is exclusive in the Data API, so it is one day past the requested date.
    assert mock_get.call_args.kwargs["params"] == {
        "start": "2026-01-01",
        "end": "2026-01-02",
        "selections": "circulatingSupplyUSD,balanceProtocolOwnedUSD,balanceBridgeUSD",
    }
    mock_factory.assert_called_once()
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == StablecoinMetricType.TOTAL_SUPPLY
    )
    assert mock_factory.call_args.kwargs["value"] == 16_750_000_000.0


def test_fetch_rows_total_supply_skips_days_missing_a_field() -> None:
    provider = Blockworks(api_key="key")
    mock_resp = _supply_response(
        [
            [1767225600, 1_500_000_000.0, 250_000_000.0, 15_000_000_000.0],
            [1767312000, 1_400_000_000.0, None, 15_100_000_000.0],  # no bridge value
        ]
    )

    with patch.object(provider._session, "get", return_value=mock_resp):
        rows = provider.fetch_rows(
            "stablecoin_total_supply", "2026-01-01", "2026-01-02"
        )

    assert rows == [{"date": "2026-01-01", "value": 16_750_000_000.0}]


def test_get_stablecoin_circulating_supply_reads_circulating_field() -> None:
    provider = Blockworks(api_key="key")
    mock_resp = _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": "circulatingSupplyUSD", "time": False},
                ],
                "points": [[1767225600, 15_000_000_000.0]],
            },
        }
    )
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=mock_resp) as mock_get,
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric(
            "stablecoin_circulating_supply", "2026-01-01", "solana"
        )

    assert result is sentinel_metric
    assert mock_get.call_args.kwargs["params"]["selections"] == "circulatingSupplyUSD"
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == StablecoinMetricType.CIRCULATING_SUPPLY
    )
    assert mock_factory.call_args.kwargs["value"] == 15_000_000_000.0


@pytest.mark.parametrize(
    ("metric", "field", "metric_type"),
    [
        ("rwa_total_value", "circulatingSupplyUSD", RwaMetricType.TOTAL_VALUE),
        ("rwa_holders", "holders", RwaMetricType.HOLDERS),
        ("rwa_transfer_volume", "transferVolumeUSD", RwaMetricType.TRANSFER_VOLUME),
    ],
)
def test_get_rwa_metric_reads_rwa_by_chain_solana(
    metric: str, field: str, metric_type: RwaMetricType
) -> None:
    provider = Blockworks(api_key="key")
    # rwa-by-chain lists fields in catalog order; the requested one isn't
    # first, so the value has to be found through point_schema
    mock_resp = _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": "productCount", "time": False},
                    {"field": field, "time": False},
                ],
                "points": [[1767225600, 2361.0, 3_250_000_000.0]],
            },
        }
    )
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=mock_resp) as mock_get,
        patch.object(
            Rwa, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric(metric, "2026-01-01", "solana")

    assert result is sentinel_metric
    assert mock_get.call_args.args[0] == (
        "https://api.blockworks.com/query/timeseries/rwa-by-chain/1d/solana"
    )
    assert mock_get.call_args.kwargs["params"]["selections"] == field
    assert mock_factory.call_args.kwargs["metric_type"] == metric_type
    assert mock_factory.call_args.kwargs["value"] == 3_250_000_000.0


def test_fetch_rows_skips_null_values() -> None:
    provider = Blockworks(api_key="key")
    mock_resp = _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": "active-addresses", "time": False},
                ],
                "points": [[1767225600, 2_000_000], [1767312000, None]],
            },
        }
    )

    with patch.object(provider._session, "get", return_value=mock_resp):
        rows = provider.fetch_rows("overview_fee_payers", "2026-01-01", "2026-01-02")

    assert rows == [{"date": "2026-01-01", "value": 2_000_000.0}]


def test_fetch_rows_raises_on_api_error() -> None:
    provider = Blockworks(api_key="key")
    mock_resp = _mock_response({"error": "unknown query parameter", "data": None})

    with (
        patch.object(provider._session, "get", return_value=mock_resp),
        pytest.raises(RuntimeError, match="unknown query parameter"),
    ):
        provider.fetch_rows("defi_dex_volume", "2026-01-01", "2026-01-01")


def _chart_response(rows: list) -> MagicMock:
    return _mock_response({"data": rows, "page": 1, "total": len(rows)})


def _listing_response(rows: list, total_pages: int = 1) -> MagicMock:
    """Tabular (listing) model page: Solana rows whose id is a series key."""
    return _mock_response(
        {
            "error": None,
            "data": rows,
            "metadata": {"totalPages": total_pages, "totalRows": len(rows)},
        }
    )


def _series_response(fields: list, series: dict) -> MagicMock:
    """Batch timeseries response: {series key: points}, fields in point order."""
    return _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [{"field": "time", "time": True}]
                + [{"field": f, "time": False} for f in fields],
                "series": [
                    {"key": key, "entity": {}, "points": points}
                    for key, points in series.items()
                ],
            },
        }
    )


# 2026-09-26 and 2026-09-27 at 00:00 UTC
_SEP26, _SEP27 = 1790380800, 1790467200

_LENDING_PRODUCTS = [
    {"id": "kamino_kamino-lend_solana", "parentSlug": "kamino"},
    {"id": "jupiter_jupiter-lend_solana", "parentSlug": "jupiter"},
    {"id": "jupiter_jlp-loans_solana", "parentSlug": "jupiter"},
    {"id": "save_save-lend_solana", "parentSlug": "save"},
]

# point order: borrowed-usd, deposits-usd (the API's catalog order)
_LENDING_SERIES = {
    "kamino_kamino-lend_solana": [
        [_SEP26, 2_000_000_000.0, 5_000_000_000.0],
        [_SEP27, 1_100_000_000.0, 2_800_000_000.0],
    ],
    # Jupiter Lend not live on 09-26
    "jupiter_jupiter-lend_solana": [[_SEP27, 900_000_000.0, 2_200_000_000.0]],
    "jupiter_jlp-loans_solana": [[_SEP27, 80_000_000.0, 200_000_000.0]],
    # Save wound down: deposits 0, not counted as a protocol
    "save_save-lend_solana": [[_SEP26, 0.0, 0.0], [_SEP27, 0.0, 0.0]],
}


def _lending_get(*args, **kwargs) -> MagicMock:
    url = args[0]
    if "/query/tabular/" in url:
        return _listing_response(_LENDING_PRODUCTS)
    return _series_response(["borrowed-usd", "deposits-usd"], _LENDING_SERIES)


def test_fetch_rows_lending_metrics_combine_solana_products() -> None:
    provider = Blockworks(api_key="key")

    with patch.object(provider._session, "get", side_effect=_lending_get) as mock_get:
        deposits = provider.fetch_rows(
            "lending_total_deposits", "2026-09-26", "2026-09-27"
        )
        borrowed = provider.fetch_rows(
            "lending_total_borrowed", "2026-09-26", "2026-09-27"
        )
        utilization = provider.fetch_rows(
            "lending_utilization_rate", "2026-09-26", "2026-09-27"
        )
        count = provider.fetch_rows(
            "lending_protocol_count", "2026-09-26", "2026-09-27"
        )

    assert deposits == [
        {"date": "2026-09-26", "value": 5_000_000_000.0},
        {"date": "2026-09-27", "value": 5_200_000_000.0},
    ]
    assert borrowed == [
        {"date": "2026-09-26", "value": 2_000_000_000.0},
        {"date": "2026-09-27", "value": 2_080_000_000.0},
    ]
    # summed borrows / summed deposits as a 0-100 percentage
    assert [r["value"] for r in utilization] == [
        pytest.approx(40.0),
        pytest.approx(40.0),
    ]
    # distinct parentSlug with deposits > 0: Jupiter's two products count once
    assert count == [
        {"date": "2026-09-26", "value": 1.0},
        {"date": "2026-09-27", "value": 2.0},
    ]

    listing_calls = [
        c for c in mock_get.call_args_list if "/query/tabular/" in c.args[0]
    ]
    assert listing_calls[0].args[0] == (
        "https://api.blockworks.com/query/tabular/lending-protocol-products"
    )
    assert listing_calls[0].kwargs["params"]["chainEq"] == "solana"
    series_call = next(
        c for c in mock_get.call_args_list if "/query/timeseries/" in c.args[0]
    )
    assert series_call.args[0] == (
        "https://api.blockworks.com/query/timeseries/lending-protocols-by-product/1d"
    )
    assert series_call.kwargs["params"]["series"] == ",".join(
        p["id"] for p in _LENDING_PRODUCTS
    )
    assert series_call.kwargs["headers"] == {"X-Blockworks-API-Key": "key"}


def test_fetch_lending_deposits_by_app_keeps_products_separate() -> None:
    provider = Blockworks(api_key="key")

    with patch.object(provider._session, "get", side_effect=_lending_get):
        rows = provider.fetch_lending_deposits_by_app("2026-09-26", "2026-09-27")
        totals = provider.fetch_rows(
            "lending_total_deposits", "2026-09-26", "2026-09-27"
        )

    # deposits-usd, not borrowed-usd; Save has no deposits, so no rows
    assert sorted(rows, key=lambda r: (r["date"], r["app_name"])) == [
        {
            "date": "2026-09-26",
            "app_name": "kamino_kamino-lend_solana",
            "value": 5_000_000_000.0,
        },
        {
            "date": "2026-09-27",
            "app_name": "jupiter_jlp-loans_solana",
            "value": 200_000_000.0,
        },
        {
            "date": "2026-09-27",
            "app_name": "jupiter_jupiter-lend_solana",
            "value": 2_200_000_000.0,
        },
        {
            "date": "2026-09-27",
            "app_name": "kamino_kamino-lend_solana",
            "value": 2_800_000_000.0,
        },
    ]
    for total in totals:
        assert total["value"] == sum(
            r["value"] for r in rows if r["date"] == total["date"]
        )


def test_get_metric_lending_utilization_returns_lending_metric() -> None:
    provider = Blockworks(api_key="key")
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", side_effect=_lending_get),
        patch.object(
            Lending, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("lending_utilization_rate", "2026-09-27", "solana")

    assert result is sentinel_metric
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == LendingMetricType.UTILIZATION_RATE
    )
    assert mock_factory.call_args.kwargs["value"] == pytest.approx(40.0)


def _timeseries_response(field: str, points: list) -> MagicMock:
    return _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": field, "time": False},
                ],
                "points": points,
            },
        }
    )


def test_fetch_rows_fees_reads_transaction_fees_native() -> None:
    provider = Blockworks(api_key="key")
    resp = _timeseries_response(
        "transaction-fees-native", [[1767225600, 9_000.0], [1767312000, 8_500.0]]
    )

    with patch.object(provider._session, "get", return_value=resp) as mock_get:
        rows = provider.fetch_rows("overview_fees", "2026-01-01", "2026-01-02")

    assert rows == [
        {"date": "2026-01-01", "value": 9_000.0},
        {"date": "2026-01-02", "value": 8_500.0},
    ]
    # One request, read in SOL directly -- no price conversion
    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == (
        f"https://api.blockworks.com/query/timeseries/blockchains/1d/{SOLANA_NETWORK_ID}"
    )
    assert (
        mock_get.call_args.kwargs["params"]["selections"] == "transaction-fees-native"
    )


def test_fetch_rows_compute_units_reads_block_date_chart() -> None:
    provider = Blockworks(api_key="key")
    rows = [
        {
            "block_date": "2026-10-05T00:00:00+00:00",
            "avg_total_cu_per_block": 23_000_000.0,
        },
        {
            "block_date": "2026-10-04T00:00:00+00:00",
            "avg_total_cu_per_block": 24_000_000.0,
        },
    ]

    with patch.object(
        provider._session, "get", return_value=_chart_response(rows)
    ) as mock_get:
        result = provider.fetch_rows(
            "overview_compute_units", "2026-10-04", "2026-10-05"
        )

    assert result == [
        {"date": "2026-10-04", "value": 24_000_000.0},
        {"date": "2026-10-05", "value": 23_000_000.0},
    ]
    assert mock_get.call_args.args[0].endswith("/v1/charts/2000/data")
    assert mock_get.call_args.kwargs["params"]["order_by"] == "block_date"


def test_fetch_rows_median_fee_reads_fee_median_usd() -> None:
    provider = Blockworks(api_key="key")
    resp = _timeseries_response(
        "fee-median", [[1795996800, 0.00039960], [1796083200, 0.00041716]]
    )

    with patch.object(provider._session, "get", return_value=resp) as mock_get:
        rows = provider.fetch_rows("overview_median_fee", "2026-11-30", "2026-12-01")

    assert rows == [
        {"date": "2026-11-30", "value": pytest.approx(0.00039960)},
        {"date": "2026-12-01", "value": pytest.approx(0.00041716)},
    ]
    # Data API timeseries, not the old Charts API
    assert mock_get.call_args.args[0] == (
        f"https://api.blockworks.com/query/timeseries/blockchains/1d/{SOLANA_NETWORK_ID}"
    )
    assert mock_get.call_args.kwargs["params"]["selections"] == "fee-median"


def test_fetch_rows_dex_count_counts_distinct_exchanges_with_volume() -> None:
    provider = Blockworks(api_key="key")
    provider.MAX_SERIES_PER_REQUEST = 2
    routes = _listing_response(
        [
            {"id": "solana_jupiter_raydium_amm-v4", "exchangeID": "raydium"},
            {"id": "solana_okx_raydium_cpmm", "exchangeID": "raydium"},
            {"id": "solana_jupiter_orca_whirlpool", "exchangeID": "orca"},
            {"id": "solana_dflow_manifest_v1", "exchangeID": "manifest"},
        ]
    )
    first = _series_response(
        ["volumeUSD"],
        {
            "solana_jupiter_raydium_amm-v4": [[_OCT10, 5.0], [_OCT11, 7.0]],
            "solana_okx_raydium_cpmm": [[_OCT11, 3.0]],
        },
    )
    second = _series_response(
        ["volumeUSD"],
        {
            "solana_jupiter_orca_whirlpool": [[_OCT10, 0.0], [_OCT11, 2.0]],
            # no volume: not counted
            "solana_dflow_manifest_v1": [[_OCT10, None]],
        },
    )

    with patch.object(
        provider._session, "get", side_effect=[routes, first, second]
    ) as mock_get:
        result = provider.fetch_rows("defi_dex_count", "2026-10-10", "2026-10-11")

    # raydium alone on 10-10 (orca had 0), raydium and orca on 10-11
    assert result == [
        {"date": "2026-10-10", "value": 1.0},
        {"date": "2026-10-11", "value": 2.0},
    ]
    listing_call, *series_calls = mock_get.call_args_list
    assert listing_call.args[0] == (
        "https://api.blockworks.com/query/tabular/dex-aggregator-volumes"
    )
    assert listing_call.kwargs["params"]["chainEq"] == "solana"
    assert listing_call.kwargs["params"]["selections"] == "id,exchangeID"
    assert [c.kwargs["params"]["series"].count(",") + 1 for c in series_calls] == [
        2,
        2,
    ]
    assert series_calls[0].args[0] == (
        "https://api.blockworks.com/query/timeseries/dex-aggregator-volumes/1d"
    )


def test_chart_paging_stops_once_past_start_date() -> None:
    provider = Blockworks(api_key="key")
    provider.CHART_PAGE_SIZE = 2
    page1 = _mock_response(
        {
            "data": [
                {"block_date": "2026-10-05", "avg_total_cu_per_block": 5.0},
                {"block_date": "2026-10-04", "avg_total_cu_per_block": 4.0},
            ],
            "total": 100,
        }
    )
    page2 = _mock_response(
        {
            "data": [
                {"block_date": "2026-10-03", "avg_total_cu_per_block": 3.0},
                {"block_date": "2026-10-02", "avg_total_cu_per_block": 2.0},
            ],
            "total": 100,
        }
    )

    with patch.object(provider._session, "get", side_effect=[page1, page2]) as mock_get:
        result = provider.fetch_rows(
            "overview_compute_units", "2026-10-03", "2026-10-05"
        )

    # Page 2 reaches 2026-10-02 < start, so no page 3 is requested
    assert mock_get.call_count == 2
    assert [c.kwargs["params"]["page"] for c in mock_get.call_args_list] == [1, 2]
    assert mock_get.call_args.kwargs["params"]["order_dir"] == "desc"
    assert [r["date"] for r in result] == ["2026-10-03", "2026-10-04", "2026-10-05"]


def _venues_response(field: str, series: dict) -> MagicMock:
    """Batch perp-dex-protocols response: one series per venue."""
    return _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": field, "time": False},
                ],
                "series": [
                    {"key": key, "entity": {}, "points": points}
                    for key, points in series.items()
                ],
            },
        }
    )


# 2026-10-10 and 2026-10-11 at 00:00 UTC
_OCT10, _OCT11 = 1791590400, 1791676800


def test_fetch_rows_perps_volume_sums_venues_in_one_batch_call() -> None:
    provider = Blockworks(api_key="key")
    resp = _venues_response(
        "volumeUSD",
        {
            "jupiter": [[_OCT10, 60.0], [_OCT11, 100.0]],
            "phoenix": [[_OCT10, 15.0], [_OCT11, 20.0]],
            # GmTrade has no value on Oct 10, so only the others count that day
            "gmtrade": [[_OCT10, None], [_OCT11, 40.0]],
        },
    )

    with patch.object(provider._session, "get", return_value=resp) as mock_get:
        rows = provider.fetch_rows("perps_trading_volume", "2026-10-10", "2026-10-11")

    assert rows == [
        {"date": "2026-10-10", "value": 75.0},
        {"date": "2026-10-11", "value": 160.0},
    ]
    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == (
        "https://api.blockworks.com/query/timeseries/perp-dex-protocols/1d"
    )
    assert mock_get.call_args.kwargs["params"] == {
        "start": "2026-10-10",
        "end": "2026-10-12",
        "selections": "volumeUSD",
        "series": "jupiter,phoenix,gmtrade",
    }


def test_fetch_rows_perps_venue_count_counts_venues_with_volume() -> None:
    provider = Blockworks(api_key="key")
    resp = _venues_response(
        "volumeUSD",
        {
            "jupiter": [[_OCT10, 60.0], [_OCT11, 100.0]],
            "phoenix": [[_OCT10, 0.0], [_OCT11, 20.0]],
            "gmtrade": [[_OCT10, None], [_OCT11, 40.0]],
        },
    )

    with patch.object(provider._session, "get", return_value=resp):
        rows = provider.fetch_rows("perps_venue_count", "2026-10-10", "2026-10-11")

    # Oct 10: only Jupiter traded (Phoenix 0, GmTrade no data)
    assert rows == [
        {"date": "2026-10-10", "value": 1.0},
        {"date": "2026-10-11", "value": 3.0},
    ]


def test_get_metric_perps_open_interest_returns_perps_metric() -> None:
    provider = Blockworks(api_key="key")
    resp = _venues_response(
        "openInterestUSD",
        {
            "jupiter": [[_OCT11, 97.0]],
            "phoenix": [[_OCT11, 55.0]],
            "gmtrade": [[_OCT11, 214.0]],
        },
    )
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=resp),
        patch.object(
            Perps, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric(
            "perps_open_interest_double_sided", "2026-10-11", "solana"
        )

    assert result is sentinel_metric
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == PerpsMetricType.OPEN_INTEREST_DOUBLE_SIDED
    )
    assert mock_factory.call_args.kwargs["value"] == 366.0


# -- stablecoin supply by token ------------------------------------------------

_NOV22 = 1795305600  # 2026-11-22T00:00:00Z
_NOV23 = 1795392000  # 2026-11-23T00:00:00Z
_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
_USDE = "DEkqHyPN7GMRJ5cArtQFAWefqbZb33Hyf6s5iCwjEonT"


def _deployments_response(rows: list, total_pages: int = 1) -> MagicMock:
    return _mock_response(
        {
            "error": None,
            "data": rows,
            "metadata": {"totalPages": total_pages, "totalRows": len(rows)},
        }
    )


def _deployment_supply_response(series: dict) -> MagicMock:
    """stablecoins-by-deployment batch response: {series key: points}."""
    return _mock_response(
        {
            "error": None,
            "data": {
                "point_schema": [
                    {"field": "time", "time": True},
                    {"field": "circulatingSupplyUSD", "time": False},
                ],
                "series": [
                    {"key": key, "entity": {"chain": "solana"}, "points": points}
                    for key, points in series.items()
                ],
            },
        }
    )


def test_fetch_stablecoin_supply_by_token_maps_deployment_series_to_mints() -> None:
    provider = Blockworks(api_key="key")
    deployments = _deployments_response(
        [
            {"id": f"solana_{_USDC}", "symbol": "USDC", "tokenAddress": _USDC},
            {"id": f"solana_{_USDE}", "symbol": "USDe", "tokenAddress": _USDE},
            {"id": "solana_NOMINT", "symbol": "X", "tokenAddress": None},
        ]
    )
    supply = _deployment_supply_response(
        {
            f"solana_{_USDC}": [[_NOV22, 7.0e9], [_NOV23, 7.1e9]],
            # zero and null supply are dropped
            f"solana_{_USDE}": [[_NOV22, 0.0], [_NOV23, None]],
        }
    )

    with patch.object(
        provider._session, "get", side_effect=[deployments, supply]
    ) as mock_get:
        rows = provider.fetch_stablecoin_supply_by_token("2026-11-22", "2026-11-23")

    deployments_call, supply_call = mock_get.call_args_list
    assert deployments_call.args[0] == (
        "https://api.blockworks.com/query/tabular/stablecoin-deployments"
    )
    assert deployments_call.kwargs["params"]["chainEq"] == "solana"
    assert supply_call.args[0] == (
        "https://api.blockworks.com/query/timeseries/stablecoins-by-deployment/1d"
    )
    # the deployment without a mint is never requested
    assert supply_call.kwargs["params"] == {
        "start": "2026-11-22",
        "end": "2026-11-24",
        "selections": "circulatingSupplyUSD",
        "series": f"solana_{_USDC},solana_{_USDE}",
    }
    assert rows == [
        {"date": "2026-11-22", "mint_address": _USDC, "token": "USDC", "value": 7.0e9},
        {"date": "2026-11-23", "mint_address": _USDC, "token": "USDC", "value": 7.1e9},
    ]


def test_fetch_stablecoin_supply_by_token_requests_at_most_ten_series_per_call() -> (
    None
):
    provider = Blockworks(api_key="key")
    mints = [f"Mint{i:02d}" for i in range(12)]
    deployments = _deployments_response(
        [
            {"id": f"solana_{m}", "symbol": f"T{i}", "tokenAddress": m}
            for i, m in enumerate(mints)
        ]
    )
    first = _deployment_supply_response(
        {f"solana_{m}": [[_NOV23, 1.0]] for m in mints[:10]}
    )
    second = _deployment_supply_response(
        {f"solana_{m}": [[_NOV23, 1.0]] for m in mints[10:]}
    )

    with patch.object(
        provider._session, "get", side_effect=[deployments, first, second]
    ) as mock_get:
        rows = provider.fetch_stablecoin_supply_by_token("2026-11-23", "2026-11-23")

    batches = [
        c.kwargs["params"]["series"].split(",") for c in mock_get.call_args_list[1:]
    ]
    assert [len(b) for b in batches] == [10, 2]
    assert sorted(r["mint_address"] for r in rows) == sorted(mints)


def test_fetch_stablecoin_supply_by_token_pages_through_deployments() -> None:
    provider = Blockworks(api_key="key")
    page1 = _deployments_response(
        [{"id": f"solana_{_USDC}", "symbol": "USDC", "tokenAddress": _USDC}],
        total_pages=2,
    )
    page2 = _deployments_response(
        [{"id": f"solana_{_USDE}", "symbol": "USDe", "tokenAddress": _USDE}],
        total_pages=2,
    )
    supply = _deployment_supply_response(
        {f"solana_{_USDC}": [[_NOV23, 5.0]], f"solana_{_USDE}": [[_NOV23, 2.0]]}
    )

    with patch.object(
        provider._session, "get", side_effect=[page1, page2, supply]
    ) as mock_get:
        rows = provider.fetch_stablecoin_supply_by_token("2026-11-23", "2026-11-23")

    assert [c.kwargs["params"].get("page") for c in mock_get.call_args_list[:2]] == [
        1,
        2,
    ]
    assert [(r["mint_address"], r["token"]) for r in rows] == [
        (_USDC, "USDC"),
        (_USDE, "USDE"),
    ]


def test_fetch_stablecoin_supply_by_token_raises_on_deployments_error() -> None:
    provider = Blockworks(api_key="key")
    error = _mock_response({"error": "forbidden", "data": None})

    with patch.object(provider._session, "get", return_value=error):
        with pytest.raises(RuntimeError, match="forbidden"):
            provider.fetch_stablecoin_supply_by_token("2026-11-23", "2026-11-23")


def _dex_volume_response(series: dict) -> MagicMock:
    """spot-dex-protocols-by-chain batch response: {series key: points}."""
    return _series_response(["volume-usd"], series)


def test_fetch_dex_volume_by_app_sums_versions_per_exchange() -> None:
    provider = Blockworks(api_key="key")
    deployments = _listing_response(
        [
            {"id": "raydium_amm-v4_solana", "exchangeID": "raydium"},
            {"id": "raydium_clmm-v1_solana", "exchangeID": "raydium"},
            {"id": "orca_whirlpool_solana", "exchangeID": "orca"},
            {"id": "humidifi_v1_solana", "exchangeID": "humidifi"},
            {"id": "noexchange_v1_solana", "exchangeID": None},
        ]
    )
    volume = _dex_volume_response(
        {
            "raydium_amm-v4_solana": [[_NOV22, 100.0], [_NOV23, 110.0]],
            "raydium_clmm-v1_solana": [[_NOV22, 50.0], [_NOV23, None]],
            "orca_whirlpool_solana": [[_NOV22, 80.0], [_NOV23, 90.0]],
            # zero volume is dropped; an empty series contributes nothing
            "humidifi_v1_solana": [[_NOV22, 0.0]],
            "noexchange_v1_solana": [[_NOV23, 5.0]],
        }
    )

    with patch.object(
        provider._session, "get", side_effect=[deployments, volume]
    ) as mock_get:
        rows = provider.fetch_dex_volume_by_app("2026-11-22", "2026-11-23")

    listing_call, volume_call = mock_get.call_args_list
    assert listing_call.args[0] == (
        "https://api.blockworks.com/query/tabular/spot-dex-protocol-chains"
    )
    assert listing_call.kwargs["params"]["chainEq"] == "solana"
    assert volume_call.args[0] == (
        "https://api.blockworks.com/query/timeseries/spot-dex-protocols-by-chain/1d"
    )
    assert volume_call.kwargs["params"] == {
        "start": "2026-11-22",
        "end": "2026-11-24",
        "selections": "volume-usd",
        "series": "raydium_amm-v4_solana,raydium_clmm-v1_solana,"
        "orca_whirlpool_solana,humidifi_v1_solana,noexchange_v1_solana",
    }
    assert rows == [
        {"date": "2026-11-22", "app_name": "orca", "value": 80.0},
        {"date": "2026-11-22", "app_name": "raydium", "value": 150.0},
        # no exchangeID: the series key is the app name, so no volume is lost
        {"date": "2026-11-23", "app_name": "noexchange_v1_solana", "value": 5.0},
        {"date": "2026-11-23", "app_name": "orca", "value": 90.0},
        {"date": "2026-11-23", "app_name": "raydium", "value": 110.0},
    ]


def test_fetch_dex_volume_by_app_requests_at_most_ten_series_per_call() -> None:
    provider = Blockworks(api_key="key")
    keys = [f"dex{i:02d}_v1_solana" for i in range(12)]
    deployments = _listing_response(
        [{"id": k, "exchangeID": k.split("_")[0]} for k in keys]
    )
    first = _dex_volume_response({k: [[_NOV23, 1.0]] for k in keys[:10]})
    second = _dex_volume_response({k: [[_NOV23, 1.0]] for k in keys[10:]})

    with patch.object(
        provider._session, "get", side_effect=[deployments, first, second]
    ) as mock_get:
        rows = provider.fetch_dex_volume_by_app("2026-11-23", "2026-11-23")

    batches = [
        c.kwargs["params"]["series"].split(",") for c in mock_get.call_args_list[1:]
    ]
    assert [len(b) for b in batches] == [10, 2]
    assert sorted(r["app_name"] for r in rows) == sorted(k.split("_")[0] for k in keys)


def test_fetch_dex_volume_by_app_raises_on_listing_error() -> None:
    provider = Blockworks(api_key="key")
    error = _mock_response({"error": "forbidden", "data": None})

    with patch.object(provider._session, "get", return_value=error):
        with pytest.raises(RuntimeError, match="forbidden"):
            provider.fetch_dex_volume_by_app("2026-11-23", "2026-11-23")


def test_fetch_perps_volume_by_app_returns_one_row_per_venue() -> None:
    provider = Blockworks(api_key="key")
    volume = _series_response(
        ["volumeUSD"],
        {
            "jupiter": [[_NOV22, 300.0], [_NOV23, 310.0]],
            "phoenix": [[_NOV22, 50.0], [_NOV23, None]],
            "gmtrade": [[_NOV22, 0.0], [_NOV23, 2.0]],
        },
    )

    with patch.object(provider._session, "get", return_value=volume) as mock_get:
        rows = provider.fetch_perps_volume_by_app("2026-11-22", "2026-11-23")
        totals = provider.fetch_rows("perps_trading_volume", "2026-11-22", "2026-11-23")

    call = mock_get.call_args_list[0]
    assert call.args[0] == (
        "https://api.blockworks.com/query/timeseries/perp-dex-protocols/1d"
    )
    assert call.kwargs["params"] == {
        "start": "2026-11-22",
        "end": "2026-11-24",
        "selections": "volumeUSD",
        "series": "jupiter,phoenix,gmtrade",
    }
    assert rows == [
        {"date": "2026-11-22", "app_name": "jupiter", "value": 300.0},
        {"date": "2026-11-23", "app_name": "jupiter", "value": 310.0},
        {"date": "2026-11-22", "app_name": "phoenix", "value": 50.0},
        {"date": "2026-11-23", "app_name": "gmtrade", "value": 2.0},
    ]
    assert totals == [
        {"date": "2026-11-22", "value": 350.0},
        {"date": "2026-11-23", "value": 312.0},
    ]


def test_fetch_perps_volume_by_app_raises_on_api_error() -> None:
    provider = Blockworks(api_key="key")
    error = _mock_response({"error": "forbidden", "data": None})

    with patch.object(provider._session, "get", return_value=error):
        with pytest.raises(RuntimeError, match="forbidden"):
            provider.fetch_perps_volume_by_app("2026-11-23", "2026-11-23")
