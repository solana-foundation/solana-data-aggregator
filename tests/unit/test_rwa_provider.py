"""Unit tests for the RWA.xyz provider."""

from __future__ import annotations

import datetime
import json
from unittest.mock import MagicMock, patch

import pytest

from metrics.rwa import Rwa as RwaMetric
from metrics.rwa import RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.rwa import Rwa


def test_get_stablecoin_total_supply_returns_stablecoin_metric() -> None:
    provider = Rwa(api_key="key")
    mock_response = {
        "results": [
            {
                "points": [
                    ["2026-01-01", 5_000_000_000.0],
                ]
            }
        ]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = mock_response
    mock_resp.raise_for_status = MagicMock()
    sentinel_metric = object()

    with (
        patch.object(provider._session, "get", return_value=mock_resp),
        patch.object(
            Stablecoin, "from_metric_type", return_value=sentinel_metric
        ) as mock_factory,
    ):
        result = provider.get_metric("stablecoin_total_supply", "2026-01-01", "solana")

    assert result is sentinel_metric
    mock_factory.assert_called_once()
    assert (
        mock_factory.call_args.kwargs["metric_type"]
        == StablecoinMetricType.TOTAL_SUPPLY
    )
    assert mock_factory.call_args.kwargs["value"] == 5_000_000_000.0


def _timeseries_resp(points):
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"results": [{"points": points}]}
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


def _sent_filters(mock_get) -> list:
    """The filter clauses of the query sent to RWA.xyz, with date clauses removed."""
    query = json.loads(mock_get.call_args.kwargs["params"]["query"])
    metric_filter, *date_filters = query["filter"]["filters"]
    assert {f["field"] for f in date_filters} == {"date"}
    return metric_filter["filters"]


@pytest.mark.parametrize(
    "metric, metric_type, unit",
    [
        ("rwa_total_value", RwaMetricType.TOTAL_VALUE, "USD"),
        ("rwa_holders", RwaMetricType.HOLDERS, "Count"),
        ("rwa_transfer_volume", RwaMetricType.TRANSFER_VOLUME, "USD"),
    ],
)
def test_get_rwa_metric_returns_rwa_model(
    metric: str, metric_type: RwaMetricType, unit: str
) -> None:
    provider = Rwa(api_key="key")

    with patch.object(
        provider._session,
        "get",
        return_value=_timeseries_resp([["2026-12-02T00:00:00.000Z", 5_200.0]]),
    ):
        result = provider.get_metric(metric, "2026-12-02", "solana")

    assert isinstance(result, RwaMetric)
    assert result.metric_type == metric_type
    assert result.unit == unit
    assert result.date == datetime.date(2026, 12, 2)
    assert result.value == 5_200.0


@pytest.mark.parametrize(
    "metric, measure_slug",
    [
        ("rwa_total_value", "bridged_token_value_dollar"),
        ("rwa_holders", "holding_addresses_count"),
        ("rwa_transfer_volume", "daily_transfer_volume_dollar"),
    ],
)
def test_rwa_query_filters_match_solana_page(metric: str, measure_slug: str) -> None:
    # The filters behind the figures on RWA.xyz's Solana page: Solana, Distributed
    # tokens, stablecoins left out (they have their own metrics).
    provider = Rwa(api_key="key")

    with patch.object(
        provider._session, "get", return_value=_timeseries_resp([])
    ) as mock_get:
        provider.fetch_rows(metric, "2026-12-01", "2026-12-02")

    assert _sent_filters(mock_get) == [
        {"operator": "equals", "field": "network_name", "value": "Solana"},
        {"operator": "equals", "field": "measure_slug", "value": measure_slug},
        {"operator": "notEquals", "field": "asset_class_id", "value": 28},
        {"operator": "equals", "field": "tokenization_type_id", "value": 3},
    ]


def test_every_metric_maps_to_a_typed_model() -> None:
    provider = Rwa(api_key="key")

    for metric in Rwa.METRIC_MAP:
        with patch.object(
            provider._session,
            "get",
            return_value=_timeseries_resp([["2026-12-02", 1.0]]),
        ):
            assert (
                provider.get_metric(metric, "2026-12-02", "solana") is not None
            ), metric


def _resp(body: dict) -> MagicMock:
    mock_resp = MagicMock()
    mock_resp.json.return_value = body
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


def test_fetch_stablecoin_supply_by_token_joins_mints_to_timeseries() -> None:
    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    usdt = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
    tokens_resp = _resp(
        {
            "results": [
                {"id": 789, "address": usdc, "asset": {"ticker": "USDC"}},
                {"id": 790, "address": usdt, "asset": {"ticker": "usdt"}},
            ],
            "pagination": {"page": 1, "pageCount": 1},
        }
    )
    timeseries_resp = _resp(
        {
            "results": [
                {
                    "group": {"id": 789, "type": "token", "name": "Solana USDC"},
                    "points": [
                        ["2026-12-06T00:00:00.000Z", 6.3e9],
                        ["2026-12-07T00:00:00.000Z", 6.9e9],
                    ],
                },
                {
                    "group": {"id": 790, "type": "token", "name": "Solana USDT"},
                    "points": [["2026-12-06", 1.8e9], ["2026-12-07", 0.0]],
                },
                {  # not in the tokens list, so no mint: dropped
                    "group": {"id": 999, "type": "token", "name": "Solana XYZ"},
                    "points": [["2026-12-06", 5.0e6]],
                },
            ],
            "pagination": {"page": 1, "pageCount": 1},
        }
    )
    provider = Rwa(api_key="key")

    with patch.object(
        provider._session, "get", side_effect=[tokens_resp, timeseries_resp]
    ) as mock_get:
        rows = provider.fetch_stablecoin_supply_by_token("2026-12-06", "2026-12-07")

    tokens_call, timeseries_call = mock_get.call_args_list
    assert tokens_call.args[0].endswith("/tokens")
    assert timeseries_call.args[0].endswith("/tokens/aggregates/timeseries")
    query = json.loads(timeseries_call.kwargs["params"]["query"])
    assert query["aggregate"]["groupBy"] == "token"
    assert query["filter"]["filters"][0]["filters"] == [
        {"operator": "equals", "field": "network_name", "value": "Solana"},
        {"operator": "equals", "field": "asset_class_id", "value": 28},
        {
            "operator": "equals",
            "field": "measure_slug",
            "value": "bridged_token_market_cap_dollar",
        },
    ]
    assert rows == [
        {"date": "2026-12-06", "mint_address": usdc, "token": "USDC", "value": 6.3e9},
        {"date": "2026-12-07", "mint_address": usdc, "token": "USDC", "value": 6.9e9},
        {"date": "2026-12-06", "mint_address": usdt, "token": "USDT", "value": 1.8e9},
    ]


def test_get_all_pages_follows_page_count() -> None:
    provider = Rwa(api_key="key")
    pages = [
        _resp({"results": [{"id": 1}], "pagination": {"page": 1, "pageCount": 2}}),
        _resp({"results": [{"id": 2}], "pagination": {"page": 2, "pageCount": 2}}),
    ]

    with patch.object(provider._session, "get", side_effect=pages) as mock_get:
        results = provider._get_all_pages("/tokens", {})

    assert results == [{"id": 1}, {"id": 2}]
    sent_pages = [
        json.loads(c.kwargs["params"]["query"])["pagination"]["page"]
        for c in mock_get.call_args_list
    ]
    assert sent_pages == [1, 2]
