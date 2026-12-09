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
