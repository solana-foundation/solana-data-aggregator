"""Unit tests for the Envio provider."""

from __future__ import annotations

import datetime
from unittest.mock import MagicMock

import pytest

from metrics.network import Network, NetworkMetricType
from metrics.overview import Overview, OverviewMetricType
from providers.envio import GRAPHQL_URL, Envio

_START = "2026-01-04"
_END = "2026-01-06"

# BigInt and float8 columns come back as JSON strings, Int as a number.
_DAILY_ROWS = [
    {
        "id": "2026-01-04",
        "slots": 216074,
        "nonVoteTxSuccess": "55106682",
        "nonVoteTxFailed": "17584721",
        "avgTps": "841.3356828703704",
    },
    {
        "id": "2026-01-05",
        "slots": 217938,
        "nonVoteTxSuccess": "62794700",
        "nonVoteTxFailed": "19397684",
        "avgTps": "951.3007407407407",
    },
    {
        "id": "2026-01-06",
        "slots": 216668,
        "nonVoteTxSuccess": "69849652",
        "nonVoteTxFailed": "23636486",
        "avgTps": "1082.0154861111112",
    },
]


def _response(payload: dict) -> MagicMock:
    response = MagicMock()
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


def _provider_with_pages(*pages: list) -> Envio:
    provider = Envio()
    provider._session = MagicMock()
    provider._session.post.side_effect = [
        _response({"data": {"DailyMetric": page}}) for page in pages
    ]
    return provider


def test_default_url_is_module_constant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIO_GRAPHQL_URL", raising=False)
    assert Envio().base_url == GRAPHQL_URL


def test_env_overrides_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIO_GRAPHQL_URL", "https://example.test/v1/graphql")
    assert Envio().base_url == "https://example.test/v1/graphql"


def test_sends_no_auth_header() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    provider.fetch_rows("overview_slots", _START, _END)

    headers = provider._session.post.call_args.kwargs["headers"]
    assert "Authorization" not in headers


def test_query_filters_to_complete_gap_free_days() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    provider.fetch_rows("overview_slots", _START, _END)

    body = provider._session.post.call_args.kwargs["json"]
    assert "complete: {_eq: true}" in body["query"]
    assert "partial: {_eq: false}" in body["query"]
    assert "gaps: {_eq: 0}" in body["query"]
    assert body["variables"]["start"] == _START
    assert body["variables"]["end"] == _END


def test_fetch_rows_slots() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    rows = provider.fetch_rows("overview_slots", _START, _END)

    assert rows == [
        {"date": "2026-01-04", "value": 216074.0},
        {"date": "2026-01-05", "value": 217938.0},
        {"date": "2026-01-06", "value": 216668.0},
    ]


def test_fetch_rows_parses_bigint_strings() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    success = provider.fetch_rows("overview_non_vote_tx_count_success", _START, _END)
    failed = provider.fetch_rows("overview_non_vote_tx_count_failed", _START, _END)

    assert [r["value"] for r in success] == [55106682.0, 62794700.0, 69849652.0]
    assert [r["value"] for r in failed] == [17584721.0, 19397684.0, 23636486.0]
    assert all(isinstance(r["value"], float) for r in success + failed)


def test_avg_tps_is_non_vote_total_over_a_day() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    rows = provider.fetch_rows("network_avg_tps", _START, _END)

    for row, raw in zip(rows, _DAILY_ROWS):
        total = int(raw["nonVoteTxSuccess"]) + int(raw["nonVoteTxFailed"])
        assert row["value"] == pytest.approx(total / 86400)


def test_metrics_share_one_request_per_range() -> None:
    provider = _provider_with_pages(_DAILY_ROWS)
    for metric in Envio.METRIC_MAP:
        provider.fetch_rows(metric, _START, _END)

    assert provider._session.post.call_count == 1


def test_pages_by_id_until_short_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Envio, "_PAGE_LIMIT", 2)
    provider = _provider_with_pages(_DAILY_ROWS[:2], _DAILY_ROWS[2:])
    rows = provider.fetch_rows("overview_slots", _START, _END)

    assert [r["date"] for r in rows] == ["2026-01-04", "2026-01-05", "2026-01-06"]
    calls = provider._session.post.call_args_list
    assert len(calls) == 2
    assert calls[0].kwargs["json"]["variables"]["after"] == ""
    assert calls[1].kwargs["json"]["variables"]["after"] == "2026-01-05"


def test_drops_rows_outside_range_and_bad_values() -> None:
    rows_in = [
        {**_DAILY_ROWS[0], "id": "2026-01-03"},
        {**_DAILY_ROWS[1], "slots": None},
        {**_DAILY_ROWS[2], "slots": "NaN"},
        {**_DAILY_ROWS[2], "id": "2026-01-07"},
    ]
    provider = _provider_with_pages(rows_in)
    assert provider.fetch_rows("overview_slots", _START, _END) == []


def test_range_before_coverage_skips_request() -> None:
    provider = _provider_with_pages()
    assert provider.fetch_rows("overview_slots", "2025-12-01", "2026-01-03") == []
    provider._session.post.assert_not_called()


def test_range_straddling_coverage_start_is_passed_through() -> None:
    provider = _provider_with_pages(_DAILY_ROWS[:1])
    rows = provider.fetch_rows("overview_slots", "2025-12-30", "2026-01-04")

    assert rows == [{"date": "2026-01-04", "value": 216074.0}]
    variables = provider._session.post.call_args.kwargs["json"]["variables"]
    assert variables["start"] == "2025-12-30"


def test_graphql_errors_raise() -> None:
    provider = Envio()
    provider._session = MagicMock()
    provider._session.post.return_value = _response(
        {"errors": [{"message": "field 'x' not found"}]}
    )
    with pytest.raises(RuntimeError, match="Envio GraphQL error"):
        provider.fetch_rows("overview_slots", _START, _END)


def test_unknown_metric_raises() -> None:
    provider = _provider_with_pages()
    with pytest.raises(ValueError, match="no_such_metric"):
        provider.fetch_rows("no_such_metric", _START, _END)


def test_get_metric_slots_returns_overview() -> None:
    provider = _provider_with_pages(_DAILY_ROWS[:1])
    result = provider.get_metric("overview_slots", "2026-01-04", "solana")

    assert isinstance(result, Overview)
    assert result.metric_type == OverviewMetricType.SLOTS
    assert result.date == datetime.date(2026, 1, 4)
    assert result.value == 216074.0


def test_get_metric_failed_returns_overview() -> None:
    provider = _provider_with_pages(_DAILY_ROWS[:1])
    result = provider.get_metric(
        "overview_non_vote_tx_count_failed", "2026-01-04", "solana"
    )

    assert isinstance(result, Overview)
    assert result.metric_type == OverviewMetricType.TX_COUNT_NON_VOTE_FAILED
    assert result.value == 17584721.0


def test_get_metric_avg_tps_returns_network() -> None:
    provider = _provider_with_pages(_DAILY_ROWS[:1])
    result = provider.get_metric("network_avg_tps", "2026-01-04", "solana")

    assert isinstance(result, Network)
    assert result.metric_type == NetworkMetricType.AVG_TPS
    assert result.value == pytest.approx(841.3356828703704)


def test_get_metric_returns_none_when_no_rows() -> None:
    provider = _provider_with_pages([])
    assert provider.get_metric("overview_slots", "2026-01-04", "solana") is None


def test_every_metric_has_methodology_and_a_type() -> None:
    typed = set(Envio._OVERVIEW_METRIC_TYPE_MAP) | set(Envio._NETWORK_METRIC_TYPE_MAP)
    assert set(Envio.METRIC_MAP) == typed
    for config in Envio.METRIC_MAP.values():
        assert config["methodology"].strip()
