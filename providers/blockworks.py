"""Blockworks Data API and Charts API provider."""

from __future__ import annotations

import datetime
import os
from typing import Any, Dict, List, Optional, Tuple

import requests

from metrics.defi import Defi, DefiMetricType
from metrics.lending import Lending, LendingMetricType
from metrics.overview import Overview, OverviewMetricType
from metrics.perps import Perps, PerpsMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.base import BaseProvider, defi_volume_rows, stablecoin_supply_rows

SOLANA_NETWORK_ID = "b204e48e-9812-43e6-a00b-5fcfd40e04a2"
SOL_ASSET_ID = "b3d5d66c-26a2-404c-9325-91dc714a722b"

# Solana perp venues included in the perps metrics (perp-dex-protocols series ids).
# Pacifica is excluded: its trades settle off-chain (Solana is only its bridge).
PERP_VENUES = ("jupiter", "phoenix", "gmtrade")


class Blockworks(BaseProvider):
    """Fetch Solana metrics from Blockworks.

    Metrics with a ``model`` key read a Data API timeseries; metrics with a
    ``chart_id`` key read a published Blockworks chart (Charts API). Metrics
    with ``venues`` read one Data API series per venue and combine them by day.
    Metrics with ``listing`` read every Solana series the listing (tabular)
    model names and combine them by day: the Data API's multichain models have
    no chain filter, so the series are picked by their ``chain`` column.
    """

    METRIC_MAP: Dict[str, Dict[str, Any]] = {
        # stablecoins-by-chain is keyed by chain slug, not network id
        "stablecoin_total_supply": {
            "model": "stablecoins-by-chain",
            "series": "solana",
            "sum_fields": (
                "circulatingSupplyUSD",
                "balanceProtocolOwnedUSD",
                "balanceBridgeUSD",
            ),
        },
        "stablecoin_circulating_supply": {
            "model": "stablecoins-by-chain",
            "series": "solana",
            "field": "circulatingSupplyUSD",
        },
        "stablecoin_transfer_volume": {
            "model": "stablecoins-by-chain",
            "series": "solana",
            "field": "transferVolumeUSD",
        },
        "stablecoin_transfer_count": {
            "model": "stablecoins-by-chain",
            "series": "solana",
            "field": "transferCount",
        },
        "stablecoin_active_addresses": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "stablecoin-active-addresses",
            "methodology": "Number of unique addresses that sent a stablecoin transfer.",
        },
        "overview_fee_payers": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "active-addresses",
        },
        "overview_sol_price": {
            "model": "asset-price",
            "series": SOL_ASSET_ID,
            "field": "close",
        },
        "overview_app_revenue": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "app-revenue-usd",
        },
        "overview_non_vote_tx_count_success": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "successful-transactions",
        },
        "overview_non_vote_tx_count_failed": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "unsuccessful-transactions",
        },
        "defi_dex_volume": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "dex-volume-usd",
        },
        "overview_fees": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "transaction-fees-native",
        },
        "overview_median_fee": {
            "model": "blockchains",
            "series": SOLANA_NETWORK_ID,
            "field": "fee-median",
            "methodology": "Median fee of non-vote transactions (successful and failed), in USD.",
        },
        # Chart 2000 ("Solana: Compute Unit Usage", Solana - Onchain Activity)
        "overview_compute_units": {
            "chart_id": 2000,
            "date_field": "block_date",
            "value_field": "avg_total_cu_per_block",
        },
        # One dex-aggregator-volumes series per Solana aggregator route (chain,
        # aggregator, DEX, version); counts DEXes aggregators routed volume to
        "defi_dex_count": {
            "model": "dex-aggregator-volumes",
            "listing": "dex-aggregator-volumes",
            "fields": ("volumeUSD",),
            "count_distinct": "exchangeID",
            "methodology": "Top spot DEXs that aggregators route to.",
        },
        # Perps: per-venue perp-dex-protocols series, summed across PERP_VENUES
        "perps_trading_volume": {
            "model": "perp-dex-protocols",
            "venues": PERP_VENUES,
            "field": "volumeUSD",
        },
        "perps_transactions": {
            "model": "perp-dex-protocols",
            "venues": PERP_VENUES,
            "field": "tradeCount",
        },
        "perps_open_interest_double_sided": {
            "model": "perp-dex-protocols",
            "venues": PERP_VENUES,
            "field": "openInterestUSD",
            "methodology": "Double-sided: long and short open interest both counted, in USD.",
        },
        "perps_venue_count": {
            "model": "perp-dex-protocols",
            "venues": PERP_VENUES,
            "field": "volumeUSD",
            # Venues with volume > 0 that day
            "count_positive": True,
        },
        # One lending-protocols-by-product series per Solana lending product
        # (protocol, product); a product Blockworks adds later is picked up
        # without a code change
        "lending_total_deposits": {
            "model": "lending-protocols-by-product",
            "listing": "lending-protocol-products",
            "fields": ("deposits-usd",),
        },
        "lending_total_borrowed": {
            "model": "lending-protocols-by-product",
            "listing": "lending-protocol-products",
            "fields": ("borrowed-usd",),
        },
        "lending_utilization_rate": {
            "model": "lending-protocols-by-product",
            "listing": "lending-protocol-products",
            # summed borrows / summed deposits as a 0-100 percentage
            "fields": ("borrowed-usd", "deposits-usd"),
            "value_scale": 100,
        },
        "lending_protocol_count": {
            "model": "lending-protocols-by-product",
            "listing": "lending-protocol-products",
            "fields": ("deposits-usd",),
            # Protocols with deposits > 0. Blockworks said to count protocolSlug,
            # but it is null for every Solana product; parentSlug groups the
            # products of one protocol (Jupiter's jupiter-lend, jlp-loans, ...)
            "count_distinct": "parentSlug",
        },
        # RWAs: rwa-by-chain is keyed by chain slug, like stablecoins-by-chain.
        # It covers tokenized real-world assets only (government debt, credit,
        # equities, commodities, strategies, other), no stablecoins.
        "rwa_total_value": {
            "model": "rwa-by-chain",
            "series": "solana",
            "field": "circulatingSupplyUSD",
            "methodology": "Circulating supply in USD of the RWA tokens Blockworks tracks on Solana: government debt, credit, equities, commodities, strategies and other RWAs, excluding stablecoins. Blockworks tracks a different set of tokens than RWA.xyz, so the totals differ.",
        },
        "rwa_holders": {
            "model": "rwa-by-chain",
            "series": "solana",
            "field": "holders",
            "methodology": "Number of addresses holding the RWA tokens Blockworks tracks on Solana, excluding stablecoins, as Blockworks reports it.",
        },
        "rwa_transfer_volume": {
            "model": "rwa-by-chain",
            "series": "solana",
            "field": "transferVolumeUSD",
            "methodology": "Daily USD transfer volume of the RWA tokens Blockworks tracks on Solana, excluding stablecoins.",
        },
    }

    BASE_URL = "https://api.blockworks.com"
    GRANULARITY = "1d"
    CHART_PAGE_SIZE = 1000
    TIMEOUT_SECONDS = 120
    # Stablecoin supply by token: the tabular model lists Solana deployments
    # (one per mint); the timeseries model has one series per deployment.
    # Timeseries requests name at most MAX_SERIES_PER_REQUEST series.
    STABLECOIN_DEPLOYMENTS_MODEL = "stablecoin-deployments"
    STABLECOIN_DEPLOYMENT_SUPPLY_MODEL = "stablecoins-by-deployment"
    # DEX volume by app: the tabular model lists Solana DEX deployments (one
    # per protocol version, e.g. raydium_clmm-v1_solana); the timeseries model
    # has one series per deployment. Summed per day they equal the blockchains
    # dex-volume-usd total that defi_dex_volume reads.
    DEX_DEPLOYMENTS_MODEL = "spot-dex-protocol-chains"
    DEX_DEPLOYMENT_VOLUME_MODEL = "spot-dex-protocols-by-chain"
    TABULAR_PAGE_SIZE = 1000
    MAX_SERIES_PER_REQUEST = 10

    def __init__(self, *, api_key: Optional[str] = None) -> None:
        resolved_api_key = api_key or self._resolve_api_key()
        if not resolved_api_key:
            raise ValueError("API key is required")
        super().__init__(
            name="Blockworks",
            base_url=self.BASE_URL,
            api_key=resolved_api_key,
        )
        self._session = requests.Session()
        # chart_id -> (earliest date covered, rows); "" means the whole chart
        self._chart_cache: Dict[int, Tuple[str, List[Dict[str, Any]]]] = {}
        # (tabular model, selections) -> Solana rows
        self._tabular_cache: Dict[Tuple[str, Tuple[str, ...]], List[Dict[str, Any]]] = (
            {}
        )

    # -- private helpers ----------------------------------------------------

    @staticmethod
    def _resolve_api_key() -> Optional[str]:
        return os.environ.get("BLOCKWORKS_API_KEY")

    def _get(self, endpoint: str, *, params: Optional[Dict[str, Any]] = None) -> dict:
        url = f"{self.base_url}{endpoint}"
        resp = self._session.get(
            url,
            headers={"X-Blockworks-API-Key": self.api_key},
            params=params or {},
            timeout=self.TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _row_date(row: Dict[str, Any], date_field: str) -> str:
        return str(row.get(date_field) or "")[:10]

    def _get_chart_rows(
        self, chart_id: int, *, date_field: str, since: str
    ) -> List[Dict[str, Any]]:
        """Return a chart's rows from `since` onward, cached per instance.

        Pages newest-first and stops once a page reaches dates before `since`,
        so long charts aren't read in full.
        """
        cached = self._chart_cache.get(chart_id)
        if cached is not None and cached[0] <= since:
            return cached[1]

        rows: List[Dict[str, Any]] = []
        covered = since
        page = 1
        while True:
            body = self._get(
                f"/v1/charts/{chart_id}/data",
                params={
                    "order_by": date_field,
                    "order_dir": "desc",
                    "limit": self.CHART_PAGE_SIZE,
                    "page": page,
                },
            )
            page_data = body.get("data") or []
            rows.extend(page_data)
            total = body.get("total") or 0
            if len(page_data) < self.CHART_PAGE_SIZE or len(rows) >= total:
                covered = ""  # reached the start of the chart
                break
            if self._row_date(page_data[-1], date_field) < since:
                break
            page += 1
        self._chart_cache[chart_id] = (covered, rows)
        return rows

    def _fetch_chart_rows(
        self, config: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        date_field = config.get("date_field", "dt")
        rows = [
            row
            for row in self._get_chart_rows(
                config["chart_id"], date_field=date_field, since=start_date
            )
            if start_date <= self._row_date(row, date_field) <= end_date
            and row.get(config["value_field"]) is not None
        ]
        return [
            {
                "date": self._row_date(row, date_field),
                "value": float(row[config["value_field"]]),
            }
            for row in sorted(rows, key=lambda r: self._row_date(r, date_field))
        ]

    def fetch_rows(
        self, metric: str, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Return normalized {"date": str, "value": Any} records for the given range (both dates inclusive)."""
        config = self.METRIC_MAP[metric]
        if "chart_id" in config:
            return self._fetch_chart_rows(config, start_date, end_date)
        if "venues" in config:
            return self._fetch_venue_rows(config, start_date, end_date)
        if "listing" in config:
            return self._fetch_listed_series_rows(config, start_date, end_date)

        return self._fetch_timeseries(config, start_date, end_date)

    def _query_timeseries(
        self,
        path: str,
        fields: Tuple[str, ...],
        start_date: str,
        end_date: str,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], List[int]]:
        """Run a Data API timeseries query; return its data and each field's point index."""
        # The Data API's `end` is exclusive; our end_date is inclusive.
        end_exclusive = datetime.date.fromisoformat(end_date) + datetime.timedelta(
            days=1
        )
        body = self._get(
            path,
            params={
                "start": start_date,
                "end": end_exclusive.isoformat(),
                "selections": ",".join(fields),
                **(extra_params or {}),
            },
        )
        if body.get("error"):
            raise RuntimeError(f"Blockworks API error: {body['error']}")
        data = body["data"]
        # Each point is [unix_ts, value, ...] in point_schema order.
        schema = [col["field"] for col in data["point_schema"]]
        return data, [schema.index(field) for field in fields]

    @staticmethod
    def _point_date(point: List[Any]) -> str:
        return (
            datetime.datetime.fromtimestamp(point[0], datetime.timezone.utc)
            .date()
            .isoformat()
        )

    def _fetch_timeseries(
        self, spec: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Fetch one Data API series as {"date", "value"} rows.

        The value is ``field``, or with ``sum_fields`` the sum of those fields;
        a day where any of them is missing is skipped rather than partially summed.
        """
        fields = tuple(spec.get("sum_fields") or (spec["field"],))
        data, idxs = self._query_timeseries(
            f"/query/timeseries/{spec['model']}/{self.GRANULARITY}/{spec['series']}",
            fields,
            start_date,
            end_date,
        )
        return [
            {
                "date": self._point_date(point),
                "value": sum(float(point[i]) for i in idxs),
            }
            for point in data.get("points", [])
            if all(point[i] is not None for i in idxs)
        ]

    def _fetch_venue_rows(
        self, config: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Fetch one field for every venue in one batch call and combine by day.

        Values are summed across venues, or with ``count_positive`` the venues
        with a value > 0 are counted. A venue with no value that day (e.g. not
        launched yet) contributes nothing.
        """
        data, (value_idx,) = self._query_timeseries(
            f"/query/timeseries/{config['model']}/{self.GRANULARITY}",
            (config["field"],),
            start_date,
            end_date,
            extra_params={"series": ",".join(config["venues"])},
        )
        per_day: Dict[str, List[float]] = {}
        for series in data.get("series", []):
            for point in series.get("points", []):
                if point[value_idx] is not None:
                    per_day.setdefault(self._point_date(point), []).append(
                        float(point[value_idx])
                    )
        if config.get("count_positive"):
            return [
                {"date": d, "value": float(sum(1 for v in vals if v > 0))}
                for d, vals in sorted(per_day.items())
            ]
        return [{"date": d, "value": sum(vals)} for d, vals in sorted(per_day.items())]

    def _solana_tabular_rows(
        self, model: str, selections: Tuple[str, ...]
    ) -> List[Dict[str, Any]]:
        """Every Solana row of a tabular (listing) model, cached per instance.

        A listing model's ``id`` is the series key of its timeseries model.
        """
        cache_key = (model, selections)
        cached = self._tabular_cache.get(cache_key)
        if cached is not None:
            return cached
        rows: List[Dict[str, Any]] = []
        page = 1
        while True:
            body = self._get(
                f"/query/tabular/{model}",
                params={
                    "chainEq": "solana",
                    "selections": ",".join(selections),
                    "pageSize": self.TABULAR_PAGE_SIZE,
                    "page": page,
                },
            )
            if body.get("error"):
                raise RuntimeError(f"Blockworks API error: {body['error']}")
            rows.extend(body.get("data") or [])
            total_pages = (body.get("metadata") or {}).get("totalPages") or 1
            if page >= total_pages:
                break
            page += 1
        self._tabular_cache[cache_key] = rows
        return rows

    def _solana_stablecoin_deployments(self) -> List[Dict[str, Any]]:
        """Every Solana stablecoin deployment ({"id", "symbol", "tokenAddress"}).

        ``id`` is the deployment's series key in the timeseries model;
        ``tokenAddress`` is the mint.
        """
        return self._solana_tabular_rows(
            self.STABLECOIN_DEPLOYMENTS_MODEL, ("id", "symbol", "tokenAddress")
        )

    def _batched_series_points(
        self,
        model: str,
        series_keys: List[str],
        fields: Tuple[str, ...],
        start_date: str,
        end_date: str,
    ) -> List[Tuple[str, List[Any], List[int]]]:
        """Read many series of one timeseries model, MAX_SERIES_PER_REQUEST per call.

        Returns (series key, point, field indexes) for every point.
        """
        out: List[Tuple[str, List[Any], List[int]]] = []
        for i in range(0, len(series_keys), self.MAX_SERIES_PER_REQUEST):
            batch = series_keys[i : i + self.MAX_SERIES_PER_REQUEST]
            data, idxs = self._query_timeseries(
                f"/query/timeseries/{model}/{self.GRANULARITY}",
                fields,
                start_date,
                end_date,
                extra_params={"series": ",".join(batch)},
            )
            for series in data.get("series", []):
                for point in series.get("points", []):
                    out.append((series.get("key"), point, idxs))
        return out

    def _fetch_listed_series_rows(
        self, config: Dict[str, Any], start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Combine every Solana series of a multichain model by day.

        With one field its values are summed; with two the first sum is divided
        by the second (times ``value_scale``), over the series that report both
        that day; with ``count_distinct`` the distinct values of that listing
        column among series with a value > 0 are counted.
        """
        group_by = config.get("count_distinct")
        selections = ("id",) + ((group_by,) if group_by else ())
        listing = {
            row["id"]: row
            for row in self._solana_tabular_rows(config["listing"], selections)
            if row.get("id")
        }
        fields = tuple(config["fields"])
        per_day: Dict[str, List[List[Any]]] = {}
        for key, point, idxs in self._batched_series_points(
            config["model"], list(listing), fields, start_date, end_date
        ):
            values = [point[i] for i in idxs]
            if key not in listing or any(v is None for v in values):
                continue
            per_day.setdefault(self._point_date(point), []).append(
                [key] + [float(v) for v in values]
            )

        result = []
        for day, entries in sorted(per_day.items()):
            if group_by:
                value = float(
                    len(
                        {
                            listing[e[0]].get(group_by)
                            for e in entries
                            if e[1] > 0 and listing[e[0]].get(group_by)
                        }
                    )
                )
            elif len(fields) == 2:
                denominator = sum(e[2] for e in entries)
                if not denominator:
                    continue
                value = (
                    sum(e[1] for e in entries)
                    / denominator
                    * config.get("value_scale", 1)
                )
            else:
                value = sum(e[1] for e in entries)
            result.append({"date": day, "value": value})
        return result

    def fetch_stablecoin_supply_by_token(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Circulating supply (USD) per Solana stablecoin per day, both dates inclusive.

        Returns {"date", "mint_address", "token", "value"} records; summing value
        per date gives the stablecoin_circulating_supply metric (Blockworks'
        stablecoins-by-chain total).
        """
        deployments = {
            d["id"]: d
            for d in self._solana_stablecoin_deployments()
            if d.get("id") and d.get("tokenAddress")
        }
        raw_rows: List[Dict[str, Any]] = [
            {
                "date": self._point_date(point),
                "mint_address": deployments[key]["tokenAddress"],
                "symbol": deployments[key].get("symbol"),
                "circulating_supply_usd": point[idxs[0]],
            }
            for key, point, idxs in self._batched_series_points(
                self.STABLECOIN_DEPLOYMENT_SUPPLY_MODEL,
                list(deployments),
                ("circulatingSupplyUSD",),
                start_date,
                end_date,
            )
            if key in deployments
        ]
        return stablecoin_supply_rows(
            raw_rows,
            date_field="date",
            mint_field="mint_address",
            token_field="symbol",
            value_field="circulating_supply_usd",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_lending_deposits_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Lending deposits (USD) per app per day, both dates inclusive.

        Reads the same series as lending_total_deposits. Returns
        {"date", "app_name", "value"} records, app_name being Blockworks'
        product id (e.g. jupiter_jlp-loans_solana), so one protocol's products
        stay separate; summing value per date gives lending_total_deposits.
        """
        config = self.METRIC_MAP["lending_total_deposits"]
        products = [
            row["id"]
            for row in self._solana_tabular_rows(config["listing"], ("id",))
            if row.get("id")
        ]
        return defi_volume_rows(
            (
                {
                    "date": self._point_date(point),
                    "product": key,
                    "deposits_usd": point[idxs[0]],
                }
                for key, point, idxs in self._batched_series_points(
                    config["model"], products, config["fields"], start_date, end_date
                )
                if key in products
            ),
            date_field="date",
            app_field="product",
            value_field="deposits_usd",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_dex_volume_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """DEX volume (USD) per app per day, both dates inclusive.

        Returns {"date", "app_name", "value"} records, app_name being Blockworks'
        exchangeID; summing value per date gives defi_dex_volume. A protocol's
        versions (e.g. Raydium AMM v4, CLMM, CPMM) are summed into one app.
        """
        deployments = {
            d["id"]: d
            for d in self._solana_tabular_rows(
                self.DEX_DEPLOYMENTS_MODEL, ("id", "exchangeID")
            )
            if d.get("id")
        }
        per_app: Dict[Tuple[str, str], float] = {}
        for key, point, idxs in self._batched_series_points(
            self.DEX_DEPLOYMENT_VOLUME_MODEL,
            list(deployments),
            ("volume-usd",),
            start_date,
            end_date,
        ):
            value = point[idxs[0]]
            if key not in deployments or value is None:
                continue
            # Fall back to the series key so volume is never silently dropped
            app = deployments[key].get("exchangeID") or key
            day = self._point_date(point)
            per_app[(day, app)] = per_app.get((day, app), 0.0) + float(value)
        return defi_volume_rows(
            (
                {"date": day, "app_name": app, "volume_usd": value}
                for (day, app), value in sorted(per_app.items())
            ),
            date_field="date",
            app_field="app_name",
            value_field="volume_usd",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_perps_volume_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Perps trading volume (USD) per venue per day, both dates inclusive.

        Reads the same series as perps_trading_volume. Returns {"date",
        "app_name", "value"} records for PERP_VENUES only, app_name being
        Blockworks' series id; summing value per date gives perps_trading_volume.
        """
        config = self.METRIC_MAP["perps_trading_volume"]
        points = self._batched_series_points(
            config["model"],
            list(config["venues"]),
            (config["field"],),
            start_date,
            end_date,
        )
        return defi_volume_rows(
            (
                {
                    "date": self._point_date(point),
                    "app_name": venue,
                    "volume_usd": point[idxs[0]],
                }
                for venue, point, idxs in points
            ),
            date_field="date",
            app_field="app_name",
            value_field="volume_usd",
            start_date=start_date,
            end_date=end_date,
        )

    # -- BaseProvider interface ---------------------------------------------

    def get_metric(
        self, metric: str, date: str, chain: str
    ) -> Stablecoin | Overview | Defi | Lending | Perps | Rwa | None:
        """Fetch one metric value and return it as a typed metric model."""
        rows = self.fetch_rows(metric, date, date)
        if not rows:
            return None

        value = rows[0]["value"]
        parsed_date = datetime.date.fromisoformat(date)

        overview_metric_map = {
            "overview_fee_payers": OverviewMetricType.FEE_PAYERS,
            "overview_sol_price": OverviewMetricType.SOL_PRICE,
            "overview_fees": OverviewMetricType.FEES,
            "overview_median_fee": OverviewMetricType.MEDIAN_FEE,
            "overview_compute_units": OverviewMetricType.COMPUTE_UNITS,
            "overview_app_revenue": OverviewMetricType.APP_REVENUE,
            "overview_non_vote_tx_count_success": OverviewMetricType.TX_COUNT_NON_VOTE_SUCCESS,
            "overview_non_vote_tx_count_failed": OverviewMetricType.TX_COUNT_NON_VOTE_FAILED,
        }
        if metric in overview_metric_map:
            return Overview.from_metric_type(
                metric_type=overview_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        defi_metric_map = {
            "defi_dex_volume": DefiMetricType.DEX_VOLUME,
            "defi_dex_count": DefiMetricType.DEX_COUNT,
        }
        if metric in defi_metric_map:
            return Defi.from_metric_type(
                metric_type=defi_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        lending_metric_map = {
            "lending_total_deposits": LendingMetricType.TOTAL_DEPOSITS,
            "lending_total_borrowed": LendingMetricType.TOTAL_BORROWED,
            "lending_utilization_rate": LendingMetricType.UTILIZATION_RATE,
            "lending_protocol_count": LendingMetricType.PROTOCOL_COUNT,
        }
        if metric in lending_metric_map:
            return Lending.from_metric_type(
                metric_type=lending_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        perps_metric_map = {
            "perps_trading_volume": PerpsMetricType.TRADING_VOLUME,
            "perps_transactions": PerpsMetricType.TRANSACTIONS,
            "perps_open_interest_double_sided": PerpsMetricType.OPEN_INTEREST_DOUBLE_SIDED,
            "perps_venue_count": PerpsMetricType.VENUE_COUNT,
        }
        if metric in perps_metric_map:
            return Perps.from_metric_type(
                metric_type=perps_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        rwa_metric_map = {
            "rwa_total_value": RwaMetricType.TOTAL_VALUE,
            "rwa_holders": RwaMetricType.HOLDERS,
            "rwa_transfer_volume": RwaMetricType.TRANSFER_VOLUME,
        }
        if metric in rwa_metric_map:
            return Rwa.from_metric_type(
                metric_type=rwa_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        stablecoin_metric_map = {
            "stablecoin_total_supply": StablecoinMetricType.TOTAL_SUPPLY,
            "stablecoin_circulating_supply": StablecoinMetricType.CIRCULATING_SUPPLY,
            "stablecoin_transfer_volume": StablecoinMetricType.TRANSFER_VOLUME,
            "stablecoin_transfer_count": StablecoinMetricType.TRANSFER_COUNT,
            "stablecoin_active_addresses": StablecoinMetricType.ACTIVE_ADDRESSES,
        }
        return Stablecoin.from_metric_type(
            metric_type=stablecoin_metric_map[metric],
            date=parsed_date,
            value=value,
        )
