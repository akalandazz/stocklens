# StockLens Research

A source-grounded research pipeline for configurable robotics and Physical AI equities. It produces a self-contained HTML report and an optional Telegram notification. It is an informational research tool, not investment advice or an automated trading system.

## Architecture

Contributors and coding agents: the rules for changing this code are in [AGENTS.md](AGENTS.md).

```text
main.py                Entry point: builds the pipeline from settings, runs it once
pipeline.py            Pipeline: runs the steps in order and records the run
steps/
  base.py               Step contract (abstract Step + RunContext) and its rules
  collect.py            CollectDataStep: runs every collector, merges, flags staleness
  analyze.py            AnalyzeCompaniesStep: LLM analysis + citation validation
  synthesize.py         SynthesizePortfolioStep: comparative assessment and caveats
  report.py             RenderReportStep: HTML report, saved to PostgreSQL
  notify.py             NotifyStep: optional Telegram message
  validation.py         Citation, ticker and qualitative-claim validation
ai/
  agents/
    analyst.py          Prompts, output schemas, analysis and synthesis over any LLMClient
  clients/
    base.py             LLMClient interface every provider implements
    streaming.py        StreamLogger: logs streamed model output as it arrives
    ollama.py           LLMClient for a local Ollama model (streamed)
    anthropic.py        LLMClient for Claude (streamed)
    deepseek.py         LLMClient for DeepSeek's hosted API (streamed)
collectors/
  yahoo.py              YahooFinanceCollector: statements, ratios, latest quote
  rss.py                RssNewsCollector: recent news mentioning the ticker
  sec.py                SecFilingsCollector: recent SEC EDGAR filings
  common.py             Shared URL and source-ID helpers
db/
  tables.py             SQLAlchemy table definitions
  repository.py         PostgreSQL repository
  migrations/           Alembic migrations
renderers/
  html.py               HtmlReportRenderer: the HTML report
  templates/report.html Page layout and styles
notifiers/
  telegram.py           TelegramNotifier: the Telegram message
interfaces.py           Abstract interfaces the steps depend on
models.py               Pydantic business contracts
```

`Pipeline` runs a fixed list of `Step` objects in order, once. Every step subclasses the abstract `Step` in `steps/base.py` and follows its rules: steps share data only through `RunContext`, take service interfaces (never concrete adapters or `Settings`) in their constructor, record a company's failure as a failed result instead of raising, and are synchronous. If a critical step raises, the run stops and is marked failed; an optional step (`NotifyStep`) only adds an issue. Every service inherits an interface from `interfaces.py` (LLM providers from `ai/clients/base.py`), so a missing method fails when the object is created.

The analysis model is chosen with `ai.provider` in `config.yml`: `ollama` (default), `anthropic` or `deepseek`. Either way `LLMAnalyst` builds the prompts and parses the structured output; the provider is a small `LLMClient`. Data comes from pluggable collectors. Each one implements `DataCollector` (in `interfaces.py`) and returns a `CollectedData` result; `CollectDataStep` receives the list of collectors from `main.build_collectors` and merges their results without knowing what any source is. To add a data source, write a collector and add it to that list. A collector that raises only adds an issue to the company's limitations; a company fails when no collector returned a financial snapshot. Today Yahoo Finance supplies market and statement data (ratios and revenue growth are calculated in Python), and SEC EDGAR filings and configured RSS feeds supply additional evidence. Company and portfolio claims must cite collected source IDs, which are validated before reports are produced. LLM-generated text never supplies financial metric values.

Tickers are processed one after another. A ticker that fails is kept as an explicit report entry while the others continue. Missing fields are printed as unavailable; financial statements older than `STALE_DATA_HOURS` are flagged. Portfolio comparisons cite their source references and do not allocate a budget or issue a buy recommendation.

## Quick start

1. Install [Ollama](https://ollama.com), pull the analysis model (`ollama pull qwen3:latest`, or change `ai.providers.ollama.model` in `config.yml`), and keep Ollama running. To use Claude instead, set `ai.provider: anthropic` in `config.yml` and `ANTHROPIC_API_KEY` in `.env`. To use DeepSeek, set `ai.provider: deepseek` and `DEEPSEEK_API_KEY` (the default model is `deepseek-flash` with thinking off; change `ai.providers.deepseek.model` or `.thinking` to change that). DeepSeek's JSON mode does not enforce a schema, so the schema is sent in the prompt and the usual validation rejects malformed answers. With either hosted provider, the collected evidence for each company is sent to that provider's API.
2. Copy `.env.example` to `.env` and fill in the secrets you need (database password, API key, Telegram token and chat ID; the Telegram pair must be set together). Then edit `config.yml`: set a contact address in `data.sources.sec.user_agent`, the desired `research.universe.tickers`, and any `data.sources.rss.feeds`. Tickers are provider symbols (Yahoo Finance suffixes may be needed for international listings).
3. Start the database and application:

   ```powershell
   docker compose up --build -d
   ```

   The application container waits for PostgreSQL, runs Alembic migrations, executes one research run, and exits (exit code 1 if the run failed). The application has no scheduler: to run it daily, schedule `docker compose run --rm research` with Windows Task Scheduler or cron.
4. Reports are written to `.\reports`. View application logs with `docker compose logs -f research`.

For local development, create a Python 3.11+ virtual environment, install `pip install -e ".[dev]"`, start PostgreSQL, then run `alembic upgrade head` followed by `python main.py` from the repository root.

## Configuration

Secrets live only in `.env` (see `.env.example`): `DATABASE_URL`, `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Every other setting lives in the committed `config.yml`, grouped into `ai`, `research`, `data` and `app` sections; a run refuses to start if that file contains a secret or an unknown key. Set `STOCKLENS_CONFIG` to use another YAML file. Priority is: environment variables > `.env` > `config.yml` > built-in defaults, so an environment variable overrides the file for one run (for example `ANALYSIS_PROVIDER=ollama` or `TICKERS=NVDA,ABB`, comma-separated; the names are listed in `config.py` `YAML_PATHS`); docker compose uses this for `DATABASE_URL` and `OLLAMA_BASE_URL`. `data.sources.rss.feeds` is a list of RSS/Atom URLs. Those feeds are filtered for ticker mentions and old articles are excluded using `data.collection.news_max_age_days`. SEC EDGAR requests use the configured `data.sources.sec.user_agent` (set `SEC_USER_AGENT` in `.env` to keep your address out of the committed file). All HTTP requests have timeouts. Requests are not retried: a failed feed, filing lookup or company is recorded in the report, and the next scheduled run tries again. (The Anthropic SDK still retries connection errors, 429s and 5xx responses itself.)

`data.freshness.stale_data_hours` compares the latest financial-statement period returned by the provider with the current UTC time. The default 4,320 hours is 180 days; financial statements are naturally less frequent than market quotes. `data.freshness.market_data_stale_hours` separately flags quotes older than 72 hours. Provider-reported period dates, currency, and missing values are retained in each company snapshot.

## Persistence and operations

Alembic stores pipeline runs, company snapshots, source references, analysis results, and historical portfolio report payloads in PostgreSQL. The generated HTML is stored under `app.output.report_dir`; Telegram messages contain the report path and run coverage. The HTML report is local to the configured report volume—publish that directory through an authenticated file service if recipients need remote access.

Use an isolated database for integration tests:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://stocklens:stocklens@localhost:5432/stocklens_test"
pytest
```

Without `TEST_DATABASE_URL`, the PostgreSQL integration test is skipped. Unit tests use fake ports and do not call external services.
