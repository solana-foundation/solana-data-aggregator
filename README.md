# Solana Data Aggregator

Collect and benchmark Solana on-chain metrics across multiple data providers.
This project standardizes provider responses into typed models with unit and integration tests.

## Backfill Requests
Please open a [backfill request](https://github.com/solana-foundation/solana-data-aggregator/issues/new?template=backfill-request.yml) indicating the following:

* Provider
* Metric(s) and/or "All"
* Date range
* Reason

Backfill requests are processed on the 1st of every month.

## Default-On Requests
If you believe a provider should be shown by default on [solana.com/data](https://solana.com/data), please open a [default-on request](https://github.com/solana-foundation/solana-data-aggregator/issues/new?template=default-on-request.yml).

## Propose a New Metric
To propose a metric for [solana.com/data](https://solana.com/data), open a [new metric request](https://github.com/solana-foundation/solana-data-aggregator/issues/new?template=new-metric-request.yml).

### Criteria
A metric must be:

1. **Daily and Solana-wide.** One value per UTC day for the whole network.
2. **Served by at least three providers.**
3. **Clearly defined.** State what is included and excluded, e.g. vote vs non-vote, or successful vs failed transactions.

### Request
The issue asks for:

* Metric name and tab
* Unit (`USD`, `SOL`, `Count`, `%`, ...)
* Definition: what is included and excluded
* Providers that can serve it, with the endpoint, metric id or table for each
* Why it matters and who will use it
* Sample values for a recent week from each provider

### Implementation
Once the request is accepted, a provider or contributor can open the PR:

1. Add the metric type and its name, unit and description to `metrics/<tab>.py`.
2. Add a `METRIC_MAP` entry keyed `<tab>_<metric>` (e.g. `defi_dex_volume`) in each `providers/<provider>.py`, with a `methodology` string.
3. Add unit tests in `tests/unit/` that mock the provider response, following the existing tests.
4. Run `make lint` and `make test`.
5. Run the metric live over a recent week and check `_output/<provider>.json` has one row per day with sensible values:
   ```bash
   python main.py --providers <provider> --metrics <tab>_<metric> --start <YYYY-MM-DD> --end <YYYY-MM-DD>
   ```
6. Put the command and a few sample rows in the PR description.

## Requirements
- Python 3.12+
- `pip` and `venv`
- API keys for the providers you want to run (see `.env.example`)

## Project Layout
- `metrics/`: typed metric models and metadata mapping
- `providers/`: provider interfaces (Allium, Bitquery, Blockworks, DefiLlama, Dune, Envio, Goldsky, RWA, Solscan, Stakewiz, TokenTerminal, ValidatorsApp)
- `tests/unit/`: isolated provider and model behavior tests
- `tests/integration/`: live API integration tests
- `tests/conftest.py`: shared pytest fixtures and test setup
- `requirements.in`: direct Python dependencies
- `requirements.txt`: pinned lock file with transitive dependencies and hashes (generated)
- `Makefile`: setup, lint, format, and test commands
- `_output/`: local JSON output from `main.py` (git-ignored)

## Dependencies

Direct dependencies live in `requirements.in`. `requirements.txt` is generated from that file with [pip-tools](https://github.com/jazzband/pip-tools) and pins every transitive dependency with hashes for reproducible installs.

**Set up the virtual environment and install dependencies:**

```bash
make venv   # create .venv and upgrade pip
make deps   # install from requirements.txt (runs make venv if needed)
```

`make` targets use `.venv` automatically — you do not need to activate it for `make lint`, `make test`, or other Makefile commands.

**Update the lock file** after changing `requirements.in`:

```bash
pip install pip-tools
pip-compile requirements.in --output-file=requirements.txt --generate-hashes
```

## Quick Start
1. Set up Python dependencies:
   ```bash
   make deps
   ```
2. Configure environment variables:
   ```bash
   cp .env.example .env
   # Fill in whichever API keys you have
   ```
3. Run linting and tests:
   ```bash
   make lint
   make test
   make test-integration
   ```

## Test Run (main.py)

Fetch metrics from every provider that has a key set in `.env` and write results to `_output/`.

```bash
# Run all configured providers (last 7 days)
python main.py

# Single provider, single day
python main.py --providers token_terminal --start 2026-06-15 --end 2026-06-15

# Multiple providers, custom date range
python main.py --providers allium,dune --start 2026-06-09 --end 2026-06-15

# Only the metrics you changed
python main.py --providers allium,token_terminal --metrics defi_dex_volume --start 2026-06-09 --end 2026-06-15
```

Output files are written to `_output/<provider>.json`, with all metrics for that provider in a single file. Providers without a configured API key are skipped automatically.

`--methodology` prints a JSON list of `{"provider", "metric", "description", "methodology_url"}` records for every metric with a methodology defined. Metrics without one are skipped.

## Contributing a Provider

A new provider must support at least four of the existing metrics across a minimum of two metric pages (e.g. DEX and network). See `metrics/` for the current metric definitions.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for the full text.
