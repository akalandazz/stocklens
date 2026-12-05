# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

StockLens is a source-grounded research pipeline for robotics / Physical AI equities: one invocation = one run that collects data per ticker, has an LLM write a cited qualitative analysis, renders an HTML report, stores everything in PostgreSQL, and optionally notifies Telegram. It is informational research, not investment advice — portfolio output must never allocate a budget or issue a buy recommendation.

## Commands

```powershell
pip install -e ".[dev]"            # Python 3.11+
pytest                             # all tests (pythonpath=".", testpaths=tests)
pytest tests/unit/test_steps.py                  # one file
pytest tests/unit/test_steps.py::test_name       # one test
ruff check .                       # lint (E, F, I, UP, B; line length 100)
ruff format .
alembic upgrade head               # apply migrations (needs DATABASE_URL in the environment)
python main.py                     # one research run; exit code 1 if the run FAILED
docker compose up --build -d       # Postgres + one run in a container
```

The PostgreSQL integration test (`tests/integration/`) is skipped unless `TEST_DATABASE_URL` points to an isolated database. Unit tests use fakes from `tests/unit/fakes.py` and never call external services.

Configuration (`config.py` `Settings`): secrets only in `.env` (`.env.example`; the list is `SECRET_FIELDS`), everything else in the nested `config.yml` (path override `STOCKLENS_CONFIG`). `Settings` fields and env var names stay flat (`ANALYSIS_PROVIDER`); `YAML_PATHS` maps each YAML path (`ai.provider`) to its field. Priority: env vars > `.env` > `config.yml` > defaults. The YAML source rejects secrets and unknown keys, so a new setting needs a `Settings` field and a `YAML_PATHS` entry before it can go in `config.yml` (a test checks every non-secret field has one). Unit tests never read the repo's `config.yml` (`tests/unit/conftest.py`). `ai.provider` is `ollama` (default), `anthropic` or `deepseek`.

## Architecture

`main.py` is the composition root: it is the only place that reads `Settings` and builds concrete adapters (`build_llm_client`, `build_collectors`, `build_pipeline`). `Pipeline` (`pipeline.py`) runs a fixed list of `Step`s once, persists the `PipelineRun`, and sets status: FAILED if a critical step raised or no company completed, PARTIAL if any ticker failed or `ctx.issues` is non-empty, otherwise COMPLETED.

Step order: `CollectDataStep` → `AnalyzeCompaniesStep` → `SynthesizePortfolioStep` → `RenderReportStep` → `NotifyStep` (optional, added only when Telegram token and chat ID are both set).

### Step contract (`steps/base.py`) — follow it when touching steps
1. Steps share data only through `RunContext` (bundles, results, report, report_path, issues); a step never calls another step.
2. Constructors take service interfaces and plain values only — no `Settings`, no concrete adapters, no I/O.
3. A per-company failure is data, not an exception: record a failed `CompanyResult` (helper `steps/common.py::record_company_failure`) and continue to the next ticker.
4. An exception escaping `run` fails the whole run if the step is `critical` (default True); non-critical steps only add to `ctx.issues`.
5. Steps are synchronous: no threads, sleeps or retries. Requests are not retried; the next scheduled run tries again.

### Ports and adapters
- `interfaces.py` holds the ABCs steps depend on (`DataCollector`, `CompanyAnalyst`, `PortfolioSynthesizer`, `ResearchRepository`, `ReportRenderer`, `Notifier`). LLM providers implement `LLMClient` in `ai/clients/base.py`. Every implementation (including test fakes) inherits its ABC, so a missing method fails when the object is created.
- `models.py` holds the Pydantic business contracts passed between layers.
- `ai/agents/analyst.py` (`LLMAnalyst`) owns the prompts, output schemas and parsing for both analysis and synthesis; providers (`ollama.py`, `anthropic.py`, `deepseek.py`) are thin streamed `complete_json` clients. DeepSeek's JSON mode has no schema enforcement, so its client appends the schema to the system prompt.
- Collectors (`collectors/`) each return `CollectedData`; `CollectDataStep` merges them in list order without knowing the source. To add a data source, implement `DataCollector` and add it to `main.build_collectors`. A collector that raises only adds a limitation; a company fails only when no collector produced a financial snapshot.

### Grounding rules (enforced in `steps/validation.py`)
- Every company and portfolio claim must cite source IDs that were actually collected; unknown citations fail validation.
- LLM text never supplies financial metrics: qualitative claims containing digits, currency/percent signs or words like "million"/"bps" are rejected. Numbers come only from the deterministic collector data (ratios and growth are computed in Python), shown in the report's financial table.
- The analyst leaves `sources` empty; the pipeline attaches source records after validation.

### Persistence and rendering
- `db/tables.py` + `db/repository.py` (`PostgresRepository`); schema changes need a new Alembic migration in `db/migrations/versions/`.
- `renderers/html.py` fills `renderers/templates/report.html` (shipped as package data) and writes to `app.output.report_dir`.

## Packaging gotcha
New top-level modules or packages must be added to both `pyproject.toml` (`[tool.setuptools] py-modules` / `packages`) and the explicit `COPY` lines in `Dockerfile`. Otherwise the installed package or container won't include them.
