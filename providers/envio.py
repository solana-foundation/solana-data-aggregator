"""Envio data provider."""

from __future__ import annotations

import datetime
import math
import os
from typing import Any, Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from metrics.network import Network, NetworkMetricType
from metrics.overview import Overview, OverviewMetricType
from providers.base import BaseProvider

# Public, keyless GraphQL endpoint of the Envio HyperIndex indexer that rolls
# Solana blocks up into one DailyMetric row per UTC day.
GRAPHQL_URL = "https://enviodev-d4be0cc.dedicated.hyperindex.xyz/v1/graphql"

# First complete UTC day. The indexer starts at slot 391,000,000 (3 Jan 2026),
# so 3 Jan itself is partial and never published.
COVERAGE_START = "2026-01-04"

# Only days that are complete, not partial, and gap-free (every slot present
# and parent-linked) are returned. Paged by id, since the id is the date.
_DAILY_METRIC_QUERY = """
query DailyMetrics($start: String!, $end: String!, $after: String!, $limit: Int!) {
  DailyMetric(
    where: {
      id: {_gte: $start, _lte: $end, _gt: $after}
      complete: {_eq: true}
      partial: {_eq: false}
      gaps: {_eq: 0}
    }
    order_by: {id: asc}
    limit: $limit
  ) {
    id
    slots
    nonVoteTxSuccess
    nonVoteTxFailed
    avgTps
  }
}
"""

_SOURCE_METHODOLOGY = (
    "Source: Envio HyperSync Solana data (every slot from 391,000,000), rolled up "
    "per UTC day by an Envio HyperIndex indexer. A day is published only once all "
    "its slots are present and parent-linked (no gaps). Coverage starts 2026-01-04."
)

_VOTE_METHODOLOGY = (
    "A vote transaction is any transaction whose accounts include the Vote program."
)


class Envio(BaseProvider):
    """Fetch Solana overview and network metrics from an Envio HyperIndex indexer.

    Endpoints
    ---------
    - GraphQL: ``DailyMetric`` (one row per UTC day: slots, successful and
      failed non-vote transactions, average TPS)

    All metrics come from the same rows, so the rows are fetched once per date
    range and cached on the instance. No API key required. ``ENVIO_GRAPHQL_URL``
    optionally overrides the endpoint.
    """

    BASE_URL = GRAPHQL_URL

    # (connect, read) timeouts; requests has no default and would otherwise hang.
    _TIMEOUT = (5, 60)
    _PAGE_LIMIT = 1000

    METRIC_MAP: Dict[str, Dict[str, Any]] = {
        "overview_slots": {
            "value_field": "slots",
            "methodology": (
                "Blocks produced per UTC day (one per slot with a block; skipped "
                f"slots are excluded). {_SOURCE_METHODOLOGY}"
            ),
        },
        "overview_non_vote_tx_count_success": {
            "value_field": "nonVoteTxSuccess",
            "methodology": (
                "Successful non-vote transactions per UTC day. "
                f"{_VOTE_METHODOLOGY} {_SOURCE_METHODOLOGY}"
            ),
        },
        "overview_non_vote_tx_count_failed": {
            "value_field": "nonVoteTxFailed",
            "methodology": (
                "Failed non-vote transactions per UTC day (included in a block "
                f"with an error). {_VOTE_METHODOLOGY} {_SOURCE_METHODOLOGY}"
            ),
        },
        "network_avg_tps": {
            "value_field": "avgTps",
            "methodology": (
                "Non-vote transactions (successful + failed) per UTC day divided "
                f"by 86,400 seconds. {_VOTE_METHODOLOGY} {_SOURCE_METHODOLOGY}"
            ),
        },
    }

    _OVERVIEW_METRIC_TYPE_MAP: Dict[str, OverviewMetricType] = {
        "overview_slots": OverviewMetricType.SLOTS,
        "overview_non_vote_tx_count_success": OverviewMetricType.TX_COUNT_NON_VOTE_SUCCESS,
        "overview_non_vote_tx_count_failed": OverviewMetricType.TX_COUNT_NON_VOTE_FAILED,
    }

    _NETWORK_METRIC_TYPE_MAP: Dict[str, NetworkMetricType] = {
        "network_avg_tps": NetworkMetricType.AVG_TPS,
    }

    def __init__(self, *, base_url: Optional[str] = None) -> None:
        super().__init__(
            name="Envio",
            base_url=base_url or os.environ.get("ENVIO_GRAPHQL_URL") or self.BASE_URL,
            api_key="",
        )
        self._session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            backoff_jitter=0.5,
            status_forcelist=(408, 429, 500, 502, 503, 504),
            # GraphQL reads go over POST but are idempotent, so retrying is safe.
            allowed_methods=frozenset({"POST"}),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        self._session.mount("https://", HTTPAdapter(max_retries=retry))
        # Cache: (start_date, end_date) -> DailyMetric rows
        self._cache: Dict[tuple[str, str], List[Dict[str, Any]]] = {}

    # -- private helpers ----------------------------------------------------

    @staticmethod
    def _to_float(value: Any) -> Optional[float]:
        """Coerce an API value to a finite float, or None if it can't be.

        BigInt and float8 columns arrive as JSON strings (e.g. "55106682");
        guards against schema drift and non-finite values poisoning a metric.
        """
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
        return result if math.isfinite(result) else None

    def _post(self, variables: Dict[str, Any]) -> Dict[str, Any]:
        resp = self._session.post(
            self.base_url,
            json={"query": _DAILY_METRIC_QUERY, "variables": variables},
            headers={"Content-Type": "application/json"},
            timeout=self._TIMEOUT,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("errors"):
            raise RuntimeError(f"Envio GraphQL error: {payload['errors']}")
        return payload.get("data") or {}

    def _daily_metrics(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """Return DailyMetric rows for the inclusive range, paging by id.

        Cached so the four metrics share one fetch per date range.
        """
        cache_key = (start_date, end_date)
        if cache_key in self._cache:
            return self._cache[cache_key]

        rows: List[Dict[str, Any]] = []
        after = ""
        while True:
            data = self._post(
                {
                    "start": start_date,
                    "end": end_date,
                    "after": after,
                    "limit": self._PAGE_LIMIT,
                }
            )
            page = data.get("DailyMetric") or []
            rows.extend(page)
            if len(page) < self._PAGE_LIMIT:
                break
            after = page[-1]["id"]

        self._cache[cache_key] = rows
        return rows

    # -- BaseProvider interface ---------------------------------------------

    def fetch_rows(
        self, metric: str, start_date: str, end_date: str, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Return normalized {"date": str, "value": float} records for the given range (both dates inclusive)."""
        config = self.METRIC_MAP.get(metric)
        if config is None:
            available = ", ".join(self.METRIC_MAP)
            raise ValueError(f"Unknown metric '{metric}'. Available: {available}")

        if end_date < COVERAGE_START:
            return []

        result: List[Dict[str, Any]] = []
        for row in self._daily_metrics(start_date, end_date):
            row_date = str(row.get("id", ""))[:10]
            if not row_date or not (start_date <= row_date <= end_date):
                continue
            value = self._to_float(row.get(config["value_field"]))
            if value is None:
                continue
            result.append({"date": row_date, "value": value})
        return result

    def get_metric(
        self, metric: str, date: str, chain: str
    ) -> Overview | Network | None:
        """Fetch one metric for one date and return it as a typed metric model."""
        rows = self.fetch_rows(metric, date, date)
        if not rows:
            return None

        parsed_date = datetime.date.fromisoformat(date)
        value = rows[0]["value"]

        overview_type = self._OVERVIEW_METRIC_TYPE_MAP.get(metric)
        if overview_type is not None:
            return Overview.from_metric_type(
                metric_type=overview_type, date=parsed_date, value=value
            )

        network_type = self._NETWORK_METRIC_TYPE_MAP.get(metric)
        if network_type is not None:
            return Network.from_metric_type(
                metric_type=network_type, date=parsed_date, value=value
            )

        return None
