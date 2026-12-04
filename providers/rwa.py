"""RWA data provider."""

from __future__ import annotations

import datetime
import json
import os
from typing import Any, Dict, List, Optional

import requests

from metrics.defi import Defi
from metrics.overview import Overview
from metrics.rwa import Rwa as RwaMetric
from metrics.rwa import RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.base import BaseProvider

# RWA.xyz's asset class id for stablecoins, which have their own metrics
_STABLECOINS_ASSET_CLASS_ID = 28
# Tokenization type "Distributed": tokens that can leave the issuing platform
_DISTRIBUTED_TOKENIZATION_TYPE_ID = 3


def _solana_rwa_query(measure_slug: str) -> Dict[str, Any]:
    """Daily Solana total of one measure across Distributed RWAs (no stablecoins).

    Same filters as the figures on RWA.xyz's Solana page (app.rwa.xyz/networks/solana).
    """
    return {
        "filter": {
            "operator": "and",
            "filters": [
                {"operator": "equals", "field": "network_name", "value": "Solana"},
                {"operator": "equals", "field": "measure_slug", "value": measure_slug},
                {
                    "operator": "notEquals",
                    "field": "asset_class_id",
                    "value": _STABLECOINS_ASSET_CLASS_ID,
                },
                {
                    "operator": "equals",
                    "field": "tokenization_type_id",
                    "value": _DISTRIBUTED_TOKENIZATION_TYPE_ID,
                },
            ],
        },
        "aggregate": {
            "groupBy": "network",
            "aggregateFunction": "sum",
            "interval": "day",
            "mode": "stock",
        },
    }


class Rwa(BaseProvider):
    """Fetch metrics from the RWA data provider."""

    METRIC_MAP: Dict[str, Dict[str, Any]] = {
        "stablecoin_total_supply": {
            "query": {
                "filter": {
                    "operator": "and",
                    "filters": [
                        {
                            "operator": "equals",
                            "field": "network_name",
                            "value": "Solana",
                        },
                        {
                            "operator": "equals",
                            "field": "asset_class_name",
                            "value": "Stablecoins",
                        },
                        {
                            "operator": "equals",
                            "field": "measure_slug",
                            "value": "total_supply_token",
                        },
                    ],
                },
                "aggregate": {
                    "groupBy": "network",
                    "aggregateFunction": "sum",
                    "interval": "day",
                    "mode": "stock",
                },
            },
        },
        "stablecoin_transfer_volume": {
            "query": {
                "filter": {
                    "operator": "and",
                    "filters": [
                        {
                            "operator": "equals",
                            "field": "network_name",
                            "value": "Solana",
                        },
                        {
                            "operator": "equals",
                            "field": "asset_class_name",
                            "value": "Stablecoins",
                        },
                        {
                            "operator": "equals",
                            "field": "measure_slug",
                            "value": "daily_transfer_volume_dollar",
                        },
                    ],
                },
                "aggregate": {
                    "groupBy": "network",
                    "aggregateFunction": "sum",
                    "interval": "day",
                    "mode": "stock",
                },
            },
        },
        "stablecoin_transfer_count": {
            "query": {
                "filter": {
                    "operator": "and",
                    "filters": [
                        {
                            "operator": "equals",
                            "field": "network_name",
                            "value": "Solana",
                        },
                        {
                            "operator": "equals",
                            "field": "asset_class_name",
                            "value": "Stablecoins",
                        },
                        {
                            "operator": "equals",
                            "field": "measure_slug",
                            "value": "number_of_daily_transactions_count",
                        },
                    ],
                },
                "aggregate": {
                    "groupBy": "network",
                    "aggregateFunction": "sum",
                    "interval": "day",
                    "mode": "stock",
                },
            },
        },
        "stablecoin_active_addresses": {
            "query": {
                "filter": {
                    "operator": "and",
                    "filters": [
                        {
                            "operator": "equals",
                            "field": "network_name",
                            "value": "Solana",
                        },
                        {
                            "operator": "equals",
                            "field": "asset_class_name",
                            "value": "Stablecoins",
                        },
                        {
                            "operator": "equals",
                            "field": "measure_slug",
                            "value": "daily_active_addresses_count",
                        },
                    ],
                },
                "aggregate": {
                    "groupBy": "network",
                    "aggregateFunction": "sum",
                    "interval": "day",
                    "mode": "stock",
                },
            },
        },
        # RWAs: tokenized real-world assets, excluding stablecoins and crypto
        "rwa_total_value": {
            "query": _solana_rwa_query("bridged_token_value_dollar"),
            "methodology": "Value of Distributed RWAs on Solana (tokens that can move between wallets), excluding stablecoins, as RWA.xyz reports it: the Distributed Asset Value figure on its Solana page. Includes tokens held by only a few wallets, such as some fund and private-equity tokens, which other providers may leave out or value differently.",
        },
        "rwa_holders": {
            "query": _solana_rwa_query("holding_addresses_count"),
            "methodology": "Sum of per-token holder counts across Distributed RWAs on Solana, excluding stablecoins, as in the RWA Holders figure on RWA.xyz's Solana page. A wallet holding several RWAs counts once per token.",
        },
        "rwa_transfer_volume": {
            "query": _solana_rwa_query("daily_transfer_volume_dollar"),
            "methodology": "Daily USD transfer volume of Distributed RWAs on Solana, excluding stablecoins. Every transfer counts, including multi-hop moves. RWA.xyz's 30-day transfer volume figure is wider: it also counts tokens that aren't Distributed.",
        },
    }

    BASE_URL = "https://api.rwa.xyz/v4"

    def __init__(self, *, api_key: Optional[str] = None) -> None:
        resolved_api_key = api_key or self._resolve_api_key()
        if not resolved_api_key:
            raise ValueError("API key is required")
        super().__init__(
            name="Rwa",
            base_url=self.BASE_URL,
            api_key=resolved_api_key,
        )
        self._session = requests.Session()

    @property
    def headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    # -- private helpers ----------------------------------------------------

    @staticmethod
    def _resolve_api_key() -> Optional[str]:
        return os.environ.get("RWA_API_KEY")

    def _fetch_timeseries(
        self, query: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Fetch timeseries points and return normalized {"date": str, "value": float} records."""
        date_filters = [
            {"operator": "onOrAfter", "field": "date", "value": start_date},
            {"operator": "onOrBefore", "field": "date", "value": end_date},
        ]
        existing_filter = query.get("filter")
        if existing_filter:
            merged_filter = {
                "operator": "and",
                "filters": [existing_filter] + date_filters,
            }
        else:
            merged_filter = {"operator": "and", "filters": date_filters}
        query_with_dates = {**query, "filter": merged_filter}

        url = f"{self.base_url}/tokens/aggregates/timeseries"
        resp = self._session.get(
            url,
            headers=self.headers,
            params={"query": json.dumps(query_with_dates)},
            timeout=60,
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        if not results:
            return []
        rows = []
        for date_str, value in results[0].get("points", []):
            row_date = str(date_str)[:10]
            if value is not None:
                rows.append({"date": row_date, "value": float(value)})
        return rows

    # -- BaseProvider interface ---------------------------------------------

    @property
    def provider_name(self) -> str:
        return self.name

    def fetch_rows(
        self, metric: str, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Return normalized {"date": str, "value": Any} records for the given range (both dates inclusive)."""
        config = self.METRIC_MAP[metric]
        return self._fetch_timeseries(config["query"], start_date, end_date)

    def get_metric(
        self, metric: str, date: str, chain: str
    ) -> Stablecoin | Overview | Defi | RwaMetric | None:
        """Fetch one metric value and return it as a typed metric model."""
        rows = self.fetch_rows(metric, date, date)
        if not rows:
            return None

        value = rows[0]["value"]
        parsed_date = datetime.date.fromisoformat(date)

        stablecoin_metric_map = {
            "stablecoin_total_supply": StablecoinMetricType.TOTAL_SUPPLY,
            "stablecoin_transfer_volume": StablecoinMetricType.TRANSFER_VOLUME,
            "stablecoin_transfer_count": StablecoinMetricType.TRANSFER_COUNT,
            "stablecoin_active_addresses": StablecoinMetricType.ACTIVE_ADDRESSES,
        }
        if metric in stablecoin_metric_map:
            return Stablecoin.from_metric_type(
                metric_type=stablecoin_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        rwa_metric_map = {
            "rwa_total_value": RwaMetricType.TOTAL_VALUE,
            "rwa_holders": RwaMetricType.HOLDERS,
            "rwa_transfer_volume": RwaMetricType.TRANSFER_VOLUME,
        }
        if metric in rwa_metric_map:
            return RwaMetric.from_metric_type(
                metric_type=rwa_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        return None
