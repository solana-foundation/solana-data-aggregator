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
from providers.base import BaseProvider, stablecoin_supply_rows

# RWA.xyz's asset class id for stablecoins, which have their own metrics
_STABLECOINS_ASSET_CLASS_ID = 28
# Market cap as on RWA.xyz's Stablecoins page: bridged supply times price
_STABLECOIN_MARKET_CAP_MEASURE = "bridged_token_market_cap_dollar"
_PER_PAGE = 100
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
        # RWAs: tokenized real-world assets, excluding stablecoins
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

    def _get(self, path: str, query: Dict[str, Any]) -> Dict[str, Any]:
        """GET a v4 endpoint with a JSON query and return the response body."""
        resp = self._session.get(
            f"{self.base_url}{path}",
            headers=self.headers,
            params={"query": json.dumps(query)},
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()

    def _get_all_pages(self, path: str, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        """GET every page of a v4 endpoint and return all results."""
        results: List[Dict[str, Any]] = []
        page = 1
        while True:
            body = self._get(
                path, {**query, "pagination": {"page": page, "perPage": _PER_PAGE}}
            )
            results.extend(body.get("results", []))
            if page >= (body.get("pagination") or {}).get("pageCount", 1):
                return results
            page += 1

    def _solana_stablecoin_tokens(self) -> Dict[Any, Dict[str, Any]]:
        """RWA.xyz token id -> {"address", "ticker"} for every Solana stablecoin token."""
        tokens = self._get_all_pages(
            "/tokens",
            {
                "filter": {
                    "operator": "and",
                    "filters": [
                        {"operator": "equals", "field": "network_slug", "value": "solana"},
                        {"operator": "equals", "field": "asset_class_slug", "value": "stablecoins"},
                    ],
                },
            },
        )
        return {
            t["id"]: {
                "address": t.get("address"),
                "ticker": (t.get("asset") or {}).get("ticker"),
            }
            for t in tokens
        }

    def _date_filtered(
        self, query: Dict[str, Any], start_date: str, end_date: str
    ) -> Dict[str, Any]:
        """The query with its filter ANDed with start_date <= date <= end_date."""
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
        return {**query, "filter": merged_filter}

    def _fetch_timeseries(
        self, query: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Fetch timeseries points and return normalized {"date": str, "value": float} records."""
        results = self._get(
            "/tokens/aggregates/timeseries",
            self._date_filtered(query, start_date, end_date),
        ).get("results", [])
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

    def fetch_stablecoin_supply_by_token(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Market cap (USD) per Solana stablecoin per day, both dates inclusive.

        One timeseries call grouped by token for the Stablecoins page's market
        cap measure, joined to the tokens list for each token's mint address
        and ticker. Returns {"date", "mint_address", "token", "value"} records.
        """
        tokens = self._solana_stablecoin_tokens()
        query = {
            "filter": {
                "operator": "and",
                "filters": [
                    {"operator": "equals", "field": "network_name", "value": "Solana"},
                    {
                        "operator": "equals",
                        "field": "asset_class_id",
                        "value": _STABLECOINS_ASSET_CLASS_ID,
                    },
                    {
                        "operator": "equals",
                        "field": "measure_slug",
                        "value": _STABLECOIN_MARKET_CAP_MEASURE,
                    },
                ],
            },
            "aggregate": {
                "groupBy": "token",
                "aggregateFunction": "sum",
                "interval": "day",
                "mode": "stock",
            },
        }
        groups = self._get_all_pages(
            "/tokens/aggregates/timeseries",
            self._date_filtered(query, start_date, end_date),
        )
        raw_rows = []
        for group in groups:
            token = tokens.get((group.get("group") or {}).get("id"), {})
            for date_str, value in group.get("points", []):
                raw_rows.append(
                    {
                        "date": date_str,
                        "mint_address": token.get("address"),
                        "token": token.get("ticker"),
                        "value": value,
                    }
                )
        return stablecoin_supply_rows(
            raw_rows,
            date_field="date",
            mint_field="mint_address",
            token_field="token",
            value_field="value",
            start_date=start_date,
            end_date=end_date,
        )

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
