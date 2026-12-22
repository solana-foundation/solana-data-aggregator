"""DefiLlama data provider."""

from __future__ import annotations

import datetime
import os
from typing import Any, Dict, List, Optional

import requests

from metrics.defi import Defi, DefiMetricType
from metrics.lending import Lending, LendingMetricType
from metrics.overview import Overview, OverviewMetricType
from metrics.perps import Perps, PerpsMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.base import BaseProvider, defi_volume_rows, stablecoin_supply_rows

# Solana perp venues included in the perps metrics (DefiLlama protocol names in the
# protocol-breakdown charts). GMX Solana is GmTrade. Pacifica is excluded: DefiLlama
# tracks it as off-chain, not Solana.
PERP_VENUES = ("Jupiter Perpetual Exchange", "Phoenix Perp", "GMX Solana")


class DefiLlama(BaseProvider):
    """Fetch stablecoin metrics from the DefiLlama API."""

    METRIC_MAP: Dict[str, Dict[str, Any]] = {
        "stablecoin_circulating_supply": {
            "endpoint": "/stablecoins/stablecoincharts/solana",
            "value_path": ["totalCirculating", "peggedUSD"],
            "methodology": "Bridge-aware circulating supply, priced and aggregated across stablecoins and peg types.",
        },
        "stablecoin_total_supply": {
            "endpoint": "/stablecoins/stablecoincharts/solana",
            # Circulating plus unreleased (minted but held by the issuer)
            "value_paths": [
                ["totalCirculating", "peggedUSD"],
                ["totalUnreleased", "peggedUSD"],
            ],
            "methodology": "Circulating plus unreleased (issuer-held, minted but not circulating) supply of USD-pegged stablecoins.",
        },
        "stablecoin_transfer_volume": {
            "endpoint": "/stablecoins/chart/volume/chain/solana",
            "methodology": "USD value of stablecoin transfers using adjusted single-direction transfer methodologies.",
        },
        "defi_dex_volume": {
            "endpoint": "/api/v2/chart/dexs/chain/solana",
            "complete_days_only": True,
            "methodology": "Daily USD DEX trade value, sourced from adapters after bad-volume filtering.",
        },
        "defi_dex_count": {
            "endpoint": "/api/v2/chart/dexs/chain/solana/protocol-breakdown",
            "complete_days_only": True,
            "count_active_protocols": True,
            "methodology": "Spot DEX protocols with volume adapters and non-zero Solana trading activity.",
        },
        "stablecoin_count": {
            "endpoint": "/stablecoins/stablecoins",
            "count_solana_stablecoins": True,
        },
        "overview_sol_price": {
            "endpoint": "/coins/chart/coingecko:solana",
            "coins_chart": True,
        },
        "overview_app_revenue": {
            "endpoint": "/api/overview/fees/solana",
            "complete_days_only": True,
            "params": {
                "excludeTotalDataChart": "false",
                "excludeTotalDataChartBreakdown": "true",
                "dataType": "dailyAppRevenue",
            },
            "fees_overview": True,
        },
        "lending_total_deposits": {
            "lending_field": "deposits",
        },
        "lending_utilization_rate": {
            "lending_field": "utilization_rate",
        },
        "lending_total_borrowed": {
            "lending_field": "borrowed",
        },
        "lending_protocol_count": {
            "lending_field": "protocol_count",
            "methodology": "DefiLlama Lending-category protocols with non-zero Solana deposits that day.",
        },
        # Perps: per-protocol daily breakdowns, combined across PERP_VENUES
        "perps_trading_volume": {
            "endpoint": "/api/v2/chart/derivatives/chain/solana/protocol-breakdown",
            "complete_days_only": True,
            "venues": PERP_VENUES,
        },
        "perps_open_interest_single_sided": {
            "endpoint": "/api/v2/chart/open-interest/chain/solana/protocol-breakdown",
            "complete_days_only": True,
            "venues": PERP_VENUES,
            "methodology": "Single-sided: one side of each open position counted, in USD.",
        },
        "perps_venue_count": {
            "endpoint": "/api/v2/chart/derivatives/chain/solana/protocol-breakdown",
            "complete_days_only": True,
            "venues": PERP_VENUES,
            # Venues with volume > 0 that day
            "count_positive": True,
        },
        # RWAs: daily totals from DefiLlama's RWA dashboard
        "rwa_total_value": {
            "endpoint": "/rwa/chart/chain/Solana",
            "rwa_chart_field": "onChainMcap",
            "methodology": "Onchain AUM of RWAs on Solana as DefiLlama reports it: the USD value of all their supply onchain, whoever holds it. This is the Total RWA Onchain AUM figure on DefiLlama's Solana RWA page. DefiLlama tracks a different set of tokens than RWA.xyz, so the totals differ.",
        },
    }

    LENDING_CATEGORY = "Lending"
    LENDING_CHAIN = "Solana"

    BASE_URL = "https://pro-api.llama.fi"
    COINGECKO_COINS_LIST_URL = "https://api.coingecko.com/api/v3/coins/list"

    # Most points one /coins/chart request asks for (the API itself allows up to 500).
    COINS_CHART_MAX_SPAN = 365

    def __init__(self, *, api_key: Optional[str] = None) -> None:
        resolved_api_key = api_key or os.environ.get("DEFILLAMA_API_KEY") or ""
        super().__init__(
            name="DefiLlama",
            base_url=self.BASE_URL,
            api_key=resolved_api_key,
        )
        self._session = requests.Session()
        self._lending_daily: Optional[Dict[str, Dict[str, float]]] = None
        # Per-protocol deposits behind _lending_daily, filled by the same calls
        self._lending_deposits_by_app: List[Dict[str, Any]] = []

    # -- private helpers ----------------------------------------------------

    def _get(self, url: str, *, params: Optional[Dict[str, Any]] = None) -> Any:
        if self.api_key:
            url = url.replace(self.BASE_URL, f"{self.BASE_URL}/{self.api_key}", 1)
        resp = self._session.get(url, params=params or {}, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _fetch_lending_daily(self) -> Dict[str, Dict[str, float]]:
        """Aggregate Solana lending balances per day across Lending-category protocols.

        DefiLlama has no chain+category TVL chart, so this sums each protocol's
        `Solana` (TVL, net of borrows) and `Solana-borrowed` series from
        /api/protocol/{slug}. Cached on the instance since all four lending
        metrics (utilization rate is derived from the same sums) and
        fetch_lending_deposits_by_app share the same ~30 protocol calls.
        """
        if self._lending_daily is not None:
            return self._lending_daily

        protocols = self._get(f"{self.base_url}/api/protocols")
        names_by_slug = {
            p["slug"]: p.get("name") or p["slug"]
            for p in protocols
            if p.get("category") == self.LENDING_CATEGORY
            and self.LENDING_CHAIN in (p.get("chains") or [])
        }

        daily: Dict[str, Dict[str, float]] = {}
        by_app: List[Dict[str, Any]] = []
        for slug, name in names_by_slug.items():
            chain_tvls = self._get(f"{self.base_url}/api/protocol/{slug}").get(
                "chainTvls", {}
            )
            protocol_day: Dict[str, Dict[str, float]] = {}
            for series_key, field in (
                (self.LENDING_CHAIN, "tvl"),
                (f"{self.LENDING_CHAIN}-borrowed", "borrowed"),
            ):
                for entry in chain_tvls.get(series_key, {}).get("tvl", []):
                    # Series end with an intraday "now" point; keep the day's first (00:00 UTC) snapshot
                    day = protocol_day.setdefault(
                        self._ts_to_date(int(entry["date"])), {}
                    )
                    day.setdefault(field, float(entry.get("totalLiquidityUSD") or 0))

            for row_date, values in protocol_day.items():
                deposits = values.get("tvl", 0.0) + values.get("borrowed", 0.0)
                agg = daily.setdefault(
                    row_date, {"deposits": 0.0, "borrowed": 0.0, "protocol_count": 0.0}
                )
                by_app.append(
                    {"date": row_date, "protocol": name, "deposits": deposits}
                )
                agg["deposits"] += deposits
                agg["borrowed"] += values.get("borrowed", 0.0)
                if deposits > 0:
                    agg["protocol_count"] += 1

        # Ratio of the Solana-wide sums (weighted by size), not an average of per-protocol rates.
        # Days with no deposits get no utilization_rate and are skipped by fetch_rows.
        for agg in daily.values():
            if agg["deposits"] > 0:
                agg["utilization_rate"] = agg["borrowed"] / agg["deposits"] * 100

        self._lending_deposits_by_app = by_app
        self._lending_daily = daily
        return daily

    def _fetch_coins_chart_window(
        self, endpoint: str, start: datetime.date, end: datetime.date
    ) -> List[Dict[str, Any]]:
        """Daily SOL prices for one window of at most COINS_CHART_MAX_SPAN - 1 days."""
        start_ts = int(
            datetime.datetime.combine(
                start, datetime.time(hour=12), tzinfo=datetime.timezone.utc
            ).timestamp()
        )
        span = (end - start).days + 2
        raw = self._get(
            f"{self.base_url}{endpoint}",
            params={"start": start_ts, "span": span, "period": "1d"},
        )
        prices = raw.get("coins", {}).get("coingecko:solana", {}).get("prices", [])
        rows = []
        for entry in prices:
            row_date = self._ts_to_date(int(entry["timestamp"]))
            if start.isoformat() <= row_date <= end.isoformat():
                rows.append({"date": row_date, "value": float(entry["price"])})
        return rows

    def _coingecko_solana_mints(self) -> Dict[str, str]:
        """CoinGecko id -> Solana mint, from CoinGecko's public coin list."""
        resp = self._session.get(
            self.COINGECKO_COINS_LIST_URL,
            params={"include_platform": "true"},
            timeout=120,
        )
        resp.raise_for_status()
        return {
            coin["id"]: coin["platforms"]["solana"]
            for coin in resp.json()
            if (coin.get("platforms") or {}).get("solana")
        }

    def fetch_stablecoin_supply_by_token(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Circulating supply (USD) per Solana stablecoin, both dates inclusive.

        DefiLlama's per-asset list only carries the current amount, so this
        returns rows for today (UTC) only, and nothing when today is outside
        the range. Returns {"date", "mint_address", "token", "value"} records:
        - The amount is in the peg currency, converted with DefiLlama's price.
          Without a price, USD-pegged amounts are kept as is.
        - DefiLlama has no mint addresses. Mints come from CoinGecko through
          the asset's gecko_id.
        Like the other providers, a stablecoin without a mint or a USD value
        is dropped.
        """
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        if not (start_date <= today <= end_date):
            return []

        assets = self._get(
            f"{self.base_url}/stablecoins/stablecoins",
            params={"includePrices": "true"},
        ).get("peggedAssets", [])
        mints = self._coingecko_solana_mints()

        raw_rows = []
        for asset in assets:
            current = ((asset.get("chainCirculating") or {}).get("Solana") or {}).get(
                "current"
            ) or {}
            amount = sum(v for v in current.values() if isinstance(v, (int, float)))
            if amount <= 0:
                continue
            price = asset.get("price")
            if isinstance(price, (int, float)):
                value: Optional[float] = float(amount) * float(price)
            elif asset.get("pegType") == "peggedUSD":
                value = float(amount)
            else:
                value = None
            raw_rows.append(
                {
                    "date": today,
                    "mint": mints.get(asset.get("gecko_id")),
                    "symbol": asset.get("symbol"),
                    "value": value,
                }
            )
        return stablecoin_supply_rows(
            raw_rows,
            date_field="date",
            mint_field="mint",
            token_field="symbol",
            value_field="value",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_lending_deposits_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Lending deposits (USD) per app per day, both dates inclusive.

        Deposits are TVL plus borrowed, from the same calls as
        lending_total_deposits. Returns {"date", "app_name", "value"} records,
        app_name being DefiLlama's protocol name; summing value per date gives
        lending_total_deposits.
        """
        self._fetch_lending_daily()
        return defi_volume_rows(
            self._lending_deposits_by_app,
            date_field="date",
            app_field="protocol",
            value_field="deposits",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_dex_volume_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """DEX volume (USD) per app per day, both dates inclusive.

        Reads the same protocol-breakdown chart as defi_dex_count. Returns
        {"date", "app_name", "value"} records, app_name being DefiLlama's
        protocol name. Ends at yesterday (UTC) at the latest: the current
        day's row is partial, and many protocols repeat yesterday's value in it.
        """
        end_date = min(end_date, self._utc_yesterday())
        raw = self._get(
            f"{self.base_url}{self.METRIC_MAP['defi_dex_count']['endpoint']}"
        )
        chart = raw["chart"] if isinstance(raw, dict) and "chart" in raw else raw
        raw_rows = [
            {"date": self._ts_to_date(int(ts)), "protocol": protocol, "value": value}
            for ts, protocols in chart
            for protocol, value in protocols.items()
        ]
        return defi_volume_rows(
            raw_rows,
            date_field="date",
            app_field="protocol",
            value_field="value",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_perps_volume_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Perps trading volume (USD) per venue per day, both dates inclusive.

        Reads the same protocol-breakdown chart as perps_trading_volume. Returns
        {"date", "app_name", "value"} records for PERP_VENUES only, app_name
        being DefiLlama's protocol name; summing value per date gives
        perps_trading_volume. Ends at yesterday (UTC) at the latest: the current
        day's row is partial.
        """
        config = self.METRIC_MAP["perps_trading_volume"]
        end_date = min(end_date, self._utc_yesterday())
        raw = self._get(f"{self.base_url}{config['endpoint']}")
        chart = raw["chart"] if isinstance(raw, dict) and "chart" in raw else raw
        raw_rows = [
            {
                "date": self._ts_to_date(int(ts)),
                "protocol": venue,
                "value": protocols.get(venue),
            }
            for ts, protocols in chart
            for venue in config["venues"]
        ]
        return defi_volume_rows(
            raw_rows,
            date_field="date",
            app_field="protocol",
            value_field="value",
            start_date=start_date,
            end_date=end_date,
        )

    # -- BaseProvider interface ---------------------------------------------

    @staticmethod
    def _ts_to_date(ts: int) -> str:
        return (
            datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
            .date()
            .isoformat()
        )

    @staticmethod
    def _read_path(entry: Dict[str, Any], path: List[str]) -> Optional[float]:
        """Follow path through nested dicts; None when any key is missing."""
        node: Any = entry
        for key in path:
            if not isinstance(node, dict) or key not in node:
                return None
            node = node[key]
        return None if node is None else float(node)

    @staticmethod
    def _utc_today() -> str:
        return datetime.datetime.now(datetime.timezone.utc).date().isoformat()

    @classmethod
    def _utc_yesterday(cls) -> str:
        return (
            datetime.date.fromisoformat(cls._utc_today()) - datetime.timedelta(days=1)
        ).isoformat()

    def fetch_rows(
        self, metric: str, start_date: str, end_date: str, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Return normalized {"date": str, "value": float} records for the given range (both dates inclusive)."""
        config = self.METRIC_MAP.get(metric)
        if config is None:
            available = ", ".join(self.METRIC_MAP)
            raise ValueError(f"Unknown metric '{metric}'. Available: {available}")

        if config.get("complete_days_only"):
            # The current UTC day is still in progress: many protocols repeat the
            # previous day's value until their adapter updates, so stop at yesterday.
            end_date = min(end_date, self._utc_yesterday())
            if end_date < start_date:
                return []

        result = []

        if config.get("count_solana_stablecoins"):
            # /stablecoins/stablecoins only has current amounts, so the count is a
            # snapshot for today (UTC) and there is nothing to return for other days.
            today = self._utc_today()
            if not (start_date <= today <= end_date):
                return []
            raw = self._get(
                f"{self.base_url}{config['endpoint']}",
                params={"includePrices": "true"},
            )
            count = sum(
                1
                for s in raw.get("peggedAssets", [])
                if s.get("pegType") == "peggedUSD"
                and (
                    s.get("chainCirculating", {})
                    .get("Solana", {})
                    .get("current", {})
                    .get("peggedUSD", 0)
                )
                > 0
            )
            return [{"date": today, "value": float(count)}]

        if config.get("coins_chart"):
            # One request covers at most COINS_CHART_MAX_SPAN points, so longer
            # ranges are fetched in consecutive windows instead of being cut off.
            window_start = datetime.date.fromisoformat(start_date)
            last_day = datetime.date.fromisoformat(end_date)
            while window_start <= last_day:
                window_end = min(
                    window_start
                    + datetime.timedelta(days=self.COINS_CHART_MAX_SPAN - 2),
                    last_day,
                )
                result.extend(
                    self._fetch_coins_chart_window(
                        config["endpoint"], window_start, window_end
                    )
                )
                window_start = window_end + datetime.timedelta(days=1)
            return result

        if config.get("lending_field"):
            for row_date, values in sorted(self._fetch_lending_daily().items()):
                value = values.get(config["lending_field"])
                if value is None or not (start_date <= row_date <= end_date):
                    continue
                result.append({"date": row_date, "value": value})
            return result

        if config.get("rwa_chart_field"):
            # [{"timestamp", "onChainMcap", "activeAum", "defiActiveTvl"}, ...]
            raw = self._get(f"{self.base_url}{config['endpoint']}")
            for entry in raw:
                row_date = self._ts_to_date(int(entry.get("timestamp", 0)))
                value = entry.get(config["rwa_chart_field"])
                if value is None or not (start_date <= row_date <= end_date):
                    continue
                result.append({"date": row_date, "value": float(value)})
            return result

        if config.get("fees_overview"):
            raw = self._get(
                f"{self.base_url}{config['endpoint']}",
                params=config.get("params"),
            )
            for ts, value in raw.get("totalDataChart", []):
                row_date = self._ts_to_date(int(ts))
                if not (start_date <= row_date <= end_date):
                    continue
                result.append({"date": row_date, "value": float(value)})
            return result

        raw = self._get(
            f"{self.base_url}{config['endpoint']}",
            params=config.get("params"),
        )

        value_path = config.get("value_path")
        value_paths = config.get("value_paths") or (
            [value_path] if value_path else None
        )
        if value_paths:
            for entry in raw:
                row_date = self._ts_to_date(int(entry.get("date", 0)))
                if not (start_date <= row_date <= end_date):
                    continue
                parts = [self._read_path(entry, path) for path in value_paths]
                # A day missing any part would undercount the sum, so skip it
                if any(part is None for part in parts):
                    continue
                result.append({"date": row_date, "value": sum(parts)})
        elif config.get("venues"):
            chart = raw["chart"] if isinstance(raw, dict) and "chart" in raw else raw
            for ts, protocols in chart:
                row_date = self._ts_to_date(int(ts))
                if not (start_date <= row_date <= end_date):
                    continue
                # A venue with no value that day (e.g. not launched yet) contributes nothing
                values = [
                    float(protocols[v])
                    for v in config["venues"]
                    if protocols.get(v) is not None
                ]
                if not values:
                    continue
                if config.get("count_positive"):
                    value = float(sum(1 for v in values if v > 0))
                else:
                    value = sum(values)
                result.append({"date": row_date, "value": value})
        elif config.get("count_active_protocols"):
            chart = raw["chart"] if isinstance(raw, dict) and "chart" in raw else raw
            for ts, protocols in chart:
                row_date = self._ts_to_date(int(ts))
                if not (start_date <= row_date <= end_date):
                    continue
                count = sum(1 for v in protocols.values() if v and v > 0)
                result.append({"date": row_date, "value": float(count)})
        else:
            chart = raw["chart"] if isinstance(raw, dict) and "chart" in raw else raw
            for ts, value in chart:
                row_date = self._ts_to_date(int(ts))
                if not (start_date <= row_date <= end_date):
                    continue
                result.append({"date": row_date, "value": float(value)})

        return result

    def get_metric(
        self, metric: str, date: str, chain: str
    ) -> Defi | Lending | Overview | Perps | Rwa | Stablecoin | None:
        """Fetch one metric value and return it as a typed metric model."""
        rows = self.fetch_rows(metric, date, date)
        if not rows:
            return None

        value = rows[0]["value"]
        parsed_date = datetime.date.fromisoformat(date)

        overview_metric_map = {
            "overview_sol_price": OverviewMetricType.SOL_PRICE,
            "overview_app_revenue": OverviewMetricType.APP_REVENUE,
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
            "lending_utilization_rate": LendingMetricType.UTILIZATION_RATE,
            "lending_total_borrowed": LendingMetricType.TOTAL_BORROWED,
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
            "perps_open_interest_single_sided": PerpsMetricType.OPEN_INTEREST_SINGLE_SIDED,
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
            "stablecoin_count": StablecoinMetricType.COUNT,
        }
        if metric in stablecoin_metric_map:
            return Stablecoin.from_metric_type(
                metric_type=stablecoin_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        return None
