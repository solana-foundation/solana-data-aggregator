"""Allium data provider."""

from __future__ import annotations

import datetime
import os
import time
from typing import Any, Dict, List, Optional

import requests

from metrics.defi import Defi, DefiMetricType
from metrics.lending import Lending, LendingMetricType
from metrics.network import Network, NetworkMetricType
from metrics.overview import Overview, OverviewMetricType
from metrics.rwa import Rwa, RwaMetricType
from metrics.stablecoin import Stablecoin, StablecoinMetricType
from providers.base import BaseProvider, defi_volume_rows, stablecoin_supply_rows

# Solana mints of stablecoin derivatives: vault shares, lending receipts and
# yield-bearing tokens (e.g. sUSDe, a staking vault over USDe, and USDKY).
# Allium counts them as stablecoins; this follows Allium's suggested filter so
# only plain native and bridged stablecoins are counted. Every stablecoin query
# excludes them with `AND <mint column> NOT IN {excluded_mints}`.
# The traits are read from the catalog, not deployments.stablecoin_type, which
# only holds the outermost wrapper: sUSDe on Solana is "bridged" there.
# Excluding matches (rather than keeping only registry rows) still counts a
# token that is missing from the registry.
# NULL addresses are dropped because NOT IN with a NULL matches no rows.
EXCLUDED_STABLECOIN_MINTS_SQL = """(
    SELECT d.address
    FROM stablecoins.registry.deployments d
    JOIN stablecoins.registry.catalog c ON c.product_id = d.product_id
    WHERE d.chain = 'solana'
      AND d.address IS NOT NULL
      AND (
        ARRAY_CONTAINS('vault_share'::VARIANT, c.stablecoin_traits)
        OR ARRAY_CONTAINS('lending_receipt'::VARIANT, c.stablecoin_traits)
        OR ARRAY_CONTAINS('yield_bearing'::VARIANT, c.stablecoin_traits)
      )
)"""


def _solana_rwa_sql(column: str) -> str:
    """Daily Solana sum of one rwa.metrics.overview_daily column across RWA tokens.

    Allium's RWA set leaves out stablecoins and crypto-native tokens.
    """
    return f"""
        SELECT
            date,
            SUM({column}) AS value
        FROM rwa.metrics.overview_daily
        WHERE chain = 'solana'
          AND date >= DATE '{{start_date}}'
          AND date < DATEADD('day', 1, DATE '{{end_date}}')
        GROUP BY date
        ORDER BY date
    """


class Allium(BaseProvider):
    """Fetch stablecoin metrics from the Allium Explorer API."""

    METRIC_MAP: Dict[str, Dict[str, str]] = {
        "stablecoin_total_supply": {
            "date_field": "date",
            "value_field": "usd",
            "sql": """
                SELECT
                    date,
                    SUM(total_supply_usd) AS usd
                FROM solana.stablecoins.supply_distribution_daily
                WHERE date >= DATE '{start_date}'
                  AND date < DATEADD('day', 1, DATE '{end_date}')
                  AND token_address NOT IN {excluded_mints}
                GROUP BY ALL
                ORDER BY date
            """,
        },
        "stablecoin_circulating_supply": {
            "date_field": "date",
            "value_field": "usd",
            "sql": """
                SELECT
                    date,
                    SUM(circulating_supply_usd) AS usd
                FROM solana.stablecoins.supply_distribution_daily
                WHERE date >= DATE '{start_date}'
                  AND date < DATEADD('day', 1, DATE '{end_date}')
                  AND token_address NOT IN {excluded_mints}
                GROUP BY ALL
                ORDER BY date
            """,
        },
        "stablecoin_transfer_volume": {
            "date_field": "day",
            "value_field": "volume_usd",
            "methodology": "USD value of all stablecoin transfers (raw, unfiltered).",
            "sql": """
            SELECT
                DATE(block_timestamp) AS day,
                SUM(usd_amount) AS volume_usd
            FROM solana.stablecoins.transfers
            WHERE block_timestamp >= DATE '{start_date}'
              AND block_timestamp < DATEADD('day', 1, DATE '{end_date}')
              AND mint NOT IN {excluded_mints}
            GROUP BY 1
            ORDER BY 1
        """,
        },
        "stablecoin_transfer_count": {
            "date_field": "day",
            "value_field": "transfer_count",
            "sql": """
            SELECT
                DATE(block_timestamp) AS day,
                COUNT(*) AS transfer_count
            FROM solana.stablecoins.transfers
            WHERE block_timestamp >= DATE '{start_date}'
              AND block_timestamp < DATEADD('day', 1, DATE '{end_date}')
              AND mint NOT IN {excluded_mints}
            GROUP BY 1
            ORDER BY 1
        """,
        },
        "stablecoin_active_addresses": {
            "date_field": "day",
            "value_field": "active_addresses",
            "chunked": True,
            "methodology": "Unique stablecoin transfer senders and receivers (raw, unfiltered).",
            "sql": """
            SELECT
                day,
                COUNT(DISTINCT address) AS active_addresses
            FROM (
                SELECT DATE(block_timestamp) AS day, from_address AS address
                FROM solana.stablecoins.transfers
                WHERE block_timestamp >= DATE '{start_date}'
                  AND block_timestamp < DATEADD('day', 1, DATE '{end_date}')
                  AND mint NOT IN {excluded_mints}
                UNION
                SELECT DATE(block_timestamp) AS day, to_address AS address
                FROM solana.stablecoins.transfers
                WHERE block_timestamp >= DATE '{start_date}'
                  AND block_timestamp < DATEADD('day', 1, DATE '{end_date}')
                  AND mint NOT IN {excluded_mints}
            ) t
            GROUP BY day
            ORDER BY day
        """,
        },
        "overview_slots": {
            "date_field": "block_date",
            "value_field": "slots_per_day",
            "sql": """
                SELECT
                    timestamp::date AS block_date,
                    COUNT(*) AS slots_per_day
                FROM solana.raw.blocks
                WHERE timestamp >= '{start_date}'
                  AND timestamp <  DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "overview_fee_payers": {
            "date_field": "block_date",
            "value_field": "fee_payers_count",
            "sql": """
                SELECT
                    activity_date::DATE AS block_date,
                    tx_initiating_addresses AS fee_payers_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY block_date ASC
            """,
        },
        "overview_sol_price": {
            "date_field": "timestamp",
            "value_field": "price",
            "price_api": True,
        },
        "overview_tx_count_total": {
            "date_field": "activity_date",
            "value_field": "total_transactions",
            "sql": """
                SELECT
                    activity_date,
                    total_transactions
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "overview_non_vote_tx_count_success": {
            "date_field": "activity_date",
            "value_field": "success_non_voting_tx_count",
            "sql": """
                SELECT
                    activity_date,
                    success_non_voting_tx_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "overview_non_vote_tx_count_failed": {
            "date_field": "activity_date",
            "value_field": "failed_non_voting_tx_count",
            "sql": """
                SELECT
                    activity_date,
                    failed_non_voting_tx_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "overview_tx_count_vote": {
            "date_field": "activity_date",
            "value_field": "total_voting_tx_count",
            "sql": """
                SELECT
                    activity_date,
                    success_voting_tx_count + failed_voting_tx_count AS total_voting_tx_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "overview_fees": {
            "date_field": "day",
            "value_field": "total_fees_sol",
            "chunked": True,
            "sql": """
                SELECT
                    activity_date::DATE AS day,
                    transaction_fees AS total_fees_sol
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY day ASC
            """,
        },
        "overview_median_fee": {
            "date_field": "activity_date",
            "value_field": "median_transaction_fees_usd",
            "methodology": "Daily median transaction fee in USD, precomputed by Allium in solana.metrics.overview (values from 2026-11-01).",
            "sql": """
                SELECT
                    activity_date,
                    median_transaction_fees_usd
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                  AND median_transaction_fees_usd IS NOT NULL
                ORDER BY 1 ASC
            """,
        },
        "stablecoin_count": {
            "date_field": "date",
            "value_field": "distinct_usd_stablecoins",
            "sql": """
                SELECT
                    block_timestamp::date AS date,
                    COUNT(DISTINCT mint) AS distinct_usd_stablecoins
                FROM solana.stablecoins.transfers
                WHERE currency = 'usd'
                  AND block_timestamp >= '{start_date}'
                  AND block_timestamp <  DATEADD('day', 1, '{end_date}')
                  AND mint NOT IN {excluded_mints}
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "defi_dex_volume": {
            "date_field": "date",
            "value_field": "daily_volume_usd",
            "methodology": "Filters for washtrading activity.",
            "sql": """
                SELECT
                    activity_date AS date,
                    dex_volume_usd_adjusted AS daily_volume_usd
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY 1 ASC
            """,
        },
        "defi_dex_volume_unfiltered": {
            "date_field": "activity_date",
            "value_field": "dex_volume_usd",
            "methodology": "USD value of all Solana spot DEX trades, with no wash-trading filter.",
            "sql": """
                SELECT
                    activity_date,
                    dex_volume_usd
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "defi_dex_traders": {
            "date_field": "activity_date",
            "value_field": "dex_trader_count",
            "methodology": "Unique Solana DEX swap initiators; no bot filter applied.",
            "sql": """
                SELECT
                    activity_date,
                    dex_trader_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "defi_dex_count": {
            "date_field": "activity_date",
            "value_field": "active_dex_projects",
            "methodology": "Unique Solana DEX protocols by project and protocol version.",
            "sql": """
                SELECT
                    block_timestamp::date AS activity_date,
                    COUNT(DISTINCT project) AS active_dex_projects
                FROM solana.dex.trades
                WHERE block_timestamp >= '{start_date}'
                  AND block_timestamp <  DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "defi_dex_transactions": {
            "date_field": "activity_date",
            "value_field": "dex_trade_tx_count",
            "methodology": "Unique Solana DEX swap transactions; multi-hop swaps count once.",
            "sql": """
                SELECT
                    activity_date,
                    dex_trade_tx_count
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "lending_total_deposits": {
            "date_field": "activity_date",
            "value_field": "total_deposits_usd",
            "sql": """
                SELECT
                    activity_date,
                    SUM(supplied_amount_usd) AS total_deposits_usd
                FROM crosschain.metrics.lending_overview
                WHERE chain = 'solana'
                  AND activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "lending_utilization_rate": {
            "date_field": "activity_date",
            "value_field": "utilization_rate_pct",
            "sql": """
                SELECT
                    activity_date,
                    SUM(outstanding_loans_usd) / NULLIF(SUM(supplied_amount_usd), 0) * 100 AS utilization_rate_pct
                FROM crosschain.metrics.lending_overview
                WHERE chain = 'solana'
                  AND activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "lending_total_borrowed": {
            "date_field": "activity_date",
            "value_field": "total_borrowed_usd",
            "sql": """
                SELECT
                    activity_date,
                    SUM(outstanding_loans_usd) AS total_borrowed_usd
                FROM crosschain.metrics.lending_overview
                WHERE chain = 'solana'
                  AND activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "lending_protocol_count": {
            "date_field": "activity_date",
            "value_field": "number_of_protocols",
            "sql": """
                SELECT
                    activity_date,
                    COUNT(DISTINCT project) AS number_of_protocols
                FROM crosschain.metrics.lending_overview
                WHERE chain = 'solana'
                  AND activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1 ASC
            """,
        },
        "network_avg_tps": {
            "date_field": "activity_date",
            "value_field": "avg_tps",
            "methodology": "Non-vote transactions (successful + failed) per day divided by 86,400 seconds.",
            "sql": """
                SELECT
                    activity_date,
                    (success_non_voting_tx_count + failed_non_voting_tx_count) / 86400.0 AS avg_tps
                FROM solana.metrics.overview
                WHERE activity_date >= '{start_date}'
                  AND activity_date < DATEADD('day', 1, '{end_date}')
                ORDER BY activity_date ASC
            """,
        },
        "overview_compute_units": {
            "date_field": "date",
            "value_field": "avg_compute_units_per_block",
            "sql": """
                SELECT
                    block_timestamp::date AS date,
                    SUM(compute_units_consumed) / COUNT(DISTINCT block_slot) AS avg_compute_units_per_block
                FROM solana.raw.transactions
                WHERE block_timestamp >= '{start_date}'
                  AND block_timestamp <  DATEADD('day', 1, '{end_date}')
                GROUP BY 1
                ORDER BY 1
            """,
        },
        # RWAs: tokenized real-world assets, excluding stablecoins
        "rwa_total_value": {
            "date_field": "date",
            "value_field": "value",
            "methodology": "Sum of market cap (price times supply) across the RWA tokens Allium tracks on Solana. Allium's RWA set leaves out stablecoins and crypto-native tokens, and tracks a different set of tokens than RWA.xyz, so the totals differ.",
            "sql": _solana_rwa_sql("market_cap_usd"),
        },
        "rwa_holders": {
            "date_field": "date",
            "value_field": "value",
            "methodology": "Sum of per-token holder counts (addresses with a non-zero balance) across Allium's Solana RWA tokens. A wallet holding several RWAs counts once per token.",
            "sql": _solana_rwa_sql("holders"),
        },
        "rwa_transfer_volume": {
            "date_field": "date",
            "value_field": "value",
            "methodology": "USD value of transfers of Allium's Solana RWA tokens that day, excluding mints and burns.",
            "sql": _solana_rwa_sql("transfers_usd"),
        },
    }

    BASE_URL = "https://api.allium.so/api/v1"
    SOL_TOKEN_ADDRESS = "So11111111111111111111111111111111111111112"

    # Same source as stablecoin_circulating_supply, split per token instead of summed.
    STABLECOIN_SUPPLY_BY_TOKEN_SQL = """
        SELECT
            date,
            token_address,
            MAX(token_symbol) AS token_symbol,
            SUM(circulating_supply_usd) AS usd
        FROM solana.stablecoins.supply_distribution_daily
        WHERE date >= DATE '{start_date}'
          AND date < DATEADD('day', 1, DATE '{end_date}')
          AND token_address NOT IN {excluded_mints}
        GROUP BY date, token_address
        ORDER BY date
    """

    LENDING_DEPOSITS_BY_APP_SQL = """
        SELECT
            activity_date,
            project,
            SUM(supplied_amount_usd) AS deposits_usd
        FROM crosschain.metrics.lending_overview
        WHERE chain = 'solana'
          AND activity_date >= '{start_date}'
          AND activity_date < DATEADD('day', 1, '{end_date}')
        GROUP BY 1, 2
        ORDER BY 1
    """

    DEX_VOLUME_BY_APP_SQL = """
        SELECT
            block_timestamp::date AS date,
            project,
            SUM(usd_amount_adjusted) AS volume_usd
        FROM solana.dex.trades_enriched
        WHERE block_timestamp >= '{start_date}'
          AND block_timestamp < DATEADD('day', 1, '{end_date}')
        GROUP BY 1, 2
        ORDER BY 1
    """

    def __init__(self, *, api_key: Optional[str] = None) -> None:
        resolved_api_key = api_key or self._resolve_api_key()
        if not resolved_api_key:
            raise ValueError("API key is required")
        super().__init__(
            name="Allium",
            base_url=self.BASE_URL,
            api_key=resolved_api_key,
        )
        self._session = requests.Session()

    # -- private helpers ----------------------------------------------------

    @staticmethod
    def _resolve_api_key() -> Optional[str]:
        """Try env-var, then Databricks secrets."""
        return os.environ.get("ALLIUM_API_KEY")

    def _post(self, endpoint: str, payload: Optional[Dict[str, Any]] = None) -> dict:
        """Perform an authenticated POST against the Allium Explorer API."""
        url = f"{self.base_url}{endpoint}"
        headers = {"X-API-Key": self.api_key, "Content-Type": "application/json"}
        resp = self._session.post(url, headers=headers, json=payload or {}, timeout=300)
        resp.raise_for_status()
        return resp.json()

    def _run_sql(self, sql: str, retries: int = 3) -> List[Dict[str, Any]]:
        """Execute a SQL query via the Allium Explorer API (two-step: create + run)."""
        # Step 1: Create the query
        query_id = self._post(
            "/explorer/queries",
            payload={
                "title": "temp_query",
                "config": {"type": "sql", "sql": sql, "parameters": {}, "limit": 10000},
            },
        )["query_id"]

        time.sleep(1)

        # Step 2: Run by query ID (with retries for transient server errors)
        url = f"{self.base_url}/explorer/queries/{query_id}/run"
        headers = {"X-API-Key": self.api_key, "Content-Type": "application/json"}
        for attempt in range(retries):
            try:
                resp = self._session.post(url, headers=headers, json={}, timeout=300)
                resp.raise_for_status()
                return resp.json().get("data", [])
            except requests.exceptions.HTTPError as e:
                if e.response.status_code in (502, 503, 524) and attempt < retries - 1:
                    wait = 30 * (attempt + 1)
                    print(
                        f"  Timeout ({e.response.status_code}), retrying in {wait}s... "
                        f"(attempt {attempt + 2}/{retries})"
                    )
                    time.sleep(wait)
                else:
                    print(f"HTTP error: {e}")
                    raise

        return []

    def _fetch_price_rows(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """Fetch daily SOL price from the Allium Developer Prices API."""
        # end_timestamp is exclusive, so add one day to make the range inclusive
        end_dt = datetime.date.fromisoformat(end_date) + datetime.timedelta(days=1)
        payload = {
            "start_timestamp": f"{start_date}T00:00:00Z",
            "end_timestamp": f"{end_dt.isoformat()}T00:00:00Z",
            "addresses": [{"chain": "solana", "token_address": self.SOL_TOKEN_ADDRESS}],
            "time_granularity": "1d",
        }
        data = self._post("/developer/prices/history", payload=payload)
        items = data.get("items", [])
        if not items:
            return []
        return items[0].get("prices", [])

    def _run_sql_chunked(
        self, sql_template: str, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Break a query into monthly chunks for large tables."""
        all_rows: List[Dict[str, Any]] = []
        start = datetime.date.fromisoformat(start_date)
        end = datetime.date.fromisoformat(end_date)

        current = start.replace(day=1)
        while current <= end:
            month_start = max(current, start)
            if current.month == 12:
                next_month = current.replace(year=current.year + 1, month=1)
            else:
                next_month = current.replace(month=current.month + 1)
            month_end = min(next_month - datetime.timedelta(days=1), end)

            sql = sql_template.format(
                start_date=month_start.isoformat(),
                end_date=month_end.isoformat(),
                excluded_mints=EXCLUDED_STABLECOIN_MINTS_SQL,
            )
            print(f"  Chunk: {month_start} → {month_end}")
            all_rows.extend(self._run_sql(sql))

            current = next_month

        return all_rows

    # -- BaseProvider interface ---------------------------------------------

    @property
    def provider_name(self) -> str:
        return self.name

    def fetch_rows(
        self, metric: str, start_date: str, end_date: str, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Return normalized {"date": str, "value": Any} records for the given range (both dates inclusive)."""
        config = self.METRIC_MAP[metric]
        result = []
        if config.get("price_api"):
            raw_rows = self._fetch_price_rows(start_date, end_date)
        elif config.get("chunked", False):
            raw_rows = self._run_sql_chunked(config["sql"], start_date, end_date)
        else:
            raw_rows = self._run_sql(
                config["sql"].format(
                    start_date=start_date,
                    end_date=end_date,
                    excluded_mints=EXCLUDED_STABLECOIN_MINTS_SQL,
                )
            )
        for row in raw_rows:
            row_date = str(row.get(config["date_field"], ""))[:10]
            if not row_date or not (start_date <= row_date <= end_date):
                continue
            value = row.get(config["value_field"])
            if value is None:
                continue
            result.append({"date": row_date, "value": float(value)})
        return result

    def fetch_stablecoin_supply_by_token(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Circulating supply (USD) per Solana stablecoin per day, both dates inclusive.

        Returns {"date", "mint_address", "token", "value"} records; summing value
        per date gives the stablecoin_circulating_supply metric.
        """
        # Monthly chunks keep each query under the Explorer's 10,000-row limit.
        raw_rows = self._run_sql_chunked(
            self.STABLECOIN_SUPPLY_BY_TOKEN_SQL, start_date, end_date
        )
        return stablecoin_supply_rows(
            raw_rows,
            date_field="date",
            mint_field="token_address",
            token_field="token_symbol",
            value_field="usd",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_lending_deposits_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Lending deposits (USD) per app per day, both dates inclusive.

        Deposits include borrowed funds. Returns {"date", "app_name", "value"}
        records, app_name being Allium's project; summing value per date gives
        the lending_total_deposits metric.
        """
        # Monthly chunks keep each query under the Explorer's 10,000-row limit.
        raw_rows = self._run_sql_chunked(
            self.LENDING_DEPOSITS_BY_APP_SQL, start_date, end_date
        )
        return defi_volume_rows(
            raw_rows,
            date_field="activity_date",
            app_field="project",
            value_field="deposits_usd",
            start_date=start_date,
            end_date=end_date,
        )

    def fetch_dex_volume_by_app(
        self, start_date: str, end_date: str
    ) -> List[Dict[str, Any]]:
        """Wash-adjusted DEX volume (USD) per app per day, both dates inclusive.

        Returns {"date", "app_name", "value"} records, app_name being Allium's
        project; summing value per date gives the defi_dex_volume metric.
        """
        # Monthly chunks keep each scan of the trades table small.
        raw_rows = self._run_sql_chunked(
            self.DEX_VOLUME_BY_APP_SQL, start_date, end_date
        )
        return defi_volume_rows(
            raw_rows,
            date_field="date",
            app_field="project",
            value_field="volume_usd",
            start_date=start_date,
            end_date=end_date,
        )

    def get_metric(
        self, metric: str, date: str, chain: str
    ) -> Stablecoin | Overview | Defi | Lending | Network | Rwa | None:
        """Fetch one metric value and return it as a typed metric model."""
        rows = self.fetch_rows(metric, date, date)
        if not rows:
            return None

        value = rows[0]["value"]
        parsed_date = datetime.date.fromisoformat(date)

        overview_metric_map = {
            "overview_slots": OverviewMetricType.SLOTS,
            "overview_fee_payers": OverviewMetricType.FEE_PAYERS,
            "overview_sol_price": OverviewMetricType.SOL_PRICE,
            "overview_fees": OverviewMetricType.FEES,
            "overview_median_fee": OverviewMetricType.MEDIAN_FEE,
            "overview_tx_count_total": OverviewMetricType.TX_COUNT_TOTAL,
            "overview_tx_count_vote": OverviewMetricType.TX_COUNT_VOTE,
            "overview_non_vote_tx_count_success": OverviewMetricType.TX_COUNT_NON_VOTE_SUCCESS,
            "overview_non_vote_tx_count_failed": OverviewMetricType.TX_COUNT_NON_VOTE_FAILED,
            "overview_compute_units": OverviewMetricType.COMPUTE_UNITS,
        }
        if metric in overview_metric_map:
            return Overview.from_metric_type(
                metric_type=overview_metric_map[metric],
                date=parsed_date,
                value=value,
            )

        defi_metric_map = {
            "defi_dex_volume": DefiMetricType.DEX_VOLUME,
            "defi_dex_volume_unfiltered": DefiMetricType.DEX_VOLUME_UNFILTERED,
            "defi_dex_transactions": DefiMetricType.DEX_TRANSACTIONS,
            "defi_dex_traders": DefiMetricType.DEX_TRADERS,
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

        network_metric_map = {
            "network_avg_tps": NetworkMetricType.AVG_TPS,
        }
        if metric in network_metric_map:
            return Network.from_metric_type(
                metric_type=network_metric_map[metric],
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
            "stablecoin_count": StablecoinMetricType.COUNT,
        }
        return Stablecoin.from_metric_type(
            metric_type=stablecoin_metric_map[metric],
            date=parsed_date,
            value=value,
        )
