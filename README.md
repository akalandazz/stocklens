# StockLens Research

A source-grounded research pipeline for configurable robotics and Physical AI equities. It produces a self-contained HTML report and an optional Telegram notification. A separate, deterministic growth stock discovery screen (`python main.py discover`) finds and scores NYSE/NASDAQ growth companies by theme. Both are informational research tools, not investment advice or an automated trading system.

## Architecture

Contributors and coding agents: the rules for changing this code are in [AGENTS.md](AGENTS.md).

```text
main.py                Entry point: `python main.py [discover|research]` (discover by default), one run, then exit
models.py              Base model and RunStatus shared by research and discovery
core/
  pipeline.py           Step contract and rules, step runner and run-status rule for both run types
research/              Cited company research (python main.py research)
  models.py             Pydantic business contracts
  interfaces.py         Abstract interfaces the steps depend on (incl. LLMClient)
  pipeline.py           ResearchPipeline: runs the steps once and records the run
  steps/
    base.py             ResearchStep base and ResearchContext
    common.py           record_company_failure
    collect.py          CollectDataStep: runs every collector, merges, flags staleness
    analyze.py          AnalyzeCompaniesStep: LLM analysis + citation validation
    synthesize.py       SynthesizePortfolioStep: comparative assessment and caveats
    report.py           RenderReportStep: HTML report, saved to PostgreSQL
    notify.py           NotifyStep: optional Telegram message with each ticker's collected financial data
    validation.py       Citation, ticker and qualitative-claim validation
  analyst.py            LLMAnalyst: prompts, output schemas, analysis and synthesis over any LLMClient
ai/
  clients/              LLM provider adapters (the LLMClient port is in research/interfaces.py)
    streaming.py        StreamLogger: logs streamed model output as it arrives
    ollama.py           LLMClient for a local Ollama model (streamed)
    anthropic.py        LLMClient for Claude (streamed)
    deepseek.py         LLMClient for DeepSeek's hosted API (streamed)
sources/                Data-source adapters, one subpackage per run type
  research/
    yahoo.py            YahooFinanceCollector: statements, ratios, latest quote
    rss.py              RssNewsCollector: recent news mentioning the ticker
    sec.py              SecFilingsCollector: recent SEC EDGAR filings
    common.py           URL and source-ID helpers
  discovery/
    common.py           One GET with timeout; keeps API keys out of errors and provenance
    fmp.py              FmpClient: screener, profiles, market data, statements
    sec_edgar.py        SecEdgarClient: annual 10-K figures for verification
db/
  tables.py             SQLAlchemy table definitions
  research_repository.py  PostgreSQL repository for research runs
  migrations/           Alembic migrations
renderers/
  html.py               HtmlReportRenderer: the HTML report
  templates/report.html Page layout and styles
notifiers/
  telegram.py           TelegramNotifier: the research message and the discovery digest
discovery/              Growth stock discovery (python main.py discover)
  models.py             Decimal domain models with provenance
  interfaces.py         Ports: universe, market data, financial data, repository, notifier
  normalize.py          Dedup, split and acquisition flags, SEC verification
  metrics.py            Deterministic growth, margin, cash flow and balance sheet metrics
  screening.py          Theme matching, hard filters, soft growth preferences
  scoring.py            100-point growth score, separate quality score, screening ranks
  pipeline.py           DiscoveryPipeline: runs the nine discovery steps once and records the run
  steps/
    base.py             DiscoveryStep base and DiscoveryContext
    common.py           record_candidate_failure, reject_candidate
    discover.py ...     One module per step (discover ... persist, notify)
db/discovery_repository.py  PostgreSQL repository for discovery runs
```

Research and discovery are built the same way. Each run type has its own models, ports (`interfaces.py`), context, step base and pipeline; both pipelines run a fixed list of steps once through the shared runner in `core/pipeline.py`, which also holds the step rules and the run-status rule. Steps share data only through their context (`ResearchContext`, `DiscoveryContext`), take ports and plain values (never concrete adapters or `Settings`) in their constructor, record one company's failure as data instead of raising, and are synchronous. If a critical step raises, the run stops and is marked failed; an optional step (`NotifyStep`) only adds an issue. Every adapter inherits a port, so a missing method fails when the object is created. Business logic lives only in `research/` and `discovery/`; every other top-level package except `core/` is an adapter (`sources/` for data, `ai/clients/` for LLM providers, `renderers/`, `notifiers/`, `db/`). `main.py` is the only place that reads settings and builds adapters.

The analysis model is chosen with `ai.provider` in `config.yml`: `ollama` (default), `anthropic` or `deepseek`. Either way `LLMAnalyst` builds the prompts and parses the structured output; the provider is a small `LLMClient`. Data comes from pluggable collectors. Each one implements `DataCollector` (in `research/interfaces.py`) and returns a `CollectedData` result; `CollectDataStep` receives the list of collectors from `main.build_collectors` and merges their results without knowing what any source is. To add a data source, write a collector and add it to that list. A collector that raises only adds an issue to the company's limitations; a company fails when no collector returned a financial snapshot. Today Yahoo Finance supplies market and statement data (ratios and revenue growth are calculated in Python), and SEC EDGAR filings and configured RSS feeds supply additional evidence. Company and portfolio claims must cite collected source IDs, which are validated before reports are produced. LLM-generated text never supplies financial metric values.

Tickers are processed one after another. A ticker that fails is kept as an explicit report entry while the others continue. Missing fields are printed as unavailable; financial statements older than `STALE_DATA_HOURS` are flagged. Portfolio comparisons cite their source references and do not allocate a budget or issue a buy recommendation.

## Quick start

1. Install [Ollama](https://ollama.com), pull the analysis model (`ollama pull qwen3:latest`, or change `ai.providers.ollama.model` in `config.yml`), and keep Ollama running. To use Claude instead, set `ai.provider: anthropic` in `config.yml` and `ANTHROPIC_API_KEY` in `.env`. To use DeepSeek, set `ai.provider: deepseek` and `DEEPSEEK_API_KEY` (the default model is `deepseek-flash` with thinking off; change `ai.providers.deepseek.model` or `.thinking` to change that). DeepSeek's JSON mode does not enforce a schema, so the schema is sent in the prompt and the usual validation rejects malformed answers. With either hosted provider, the collected evidence for each company is sent to that provider's API.
2. Copy `.env.example` to `.env` and fill in the secrets you need (database password, API key, Telegram token and chat ID; the Telegram pair must be set together). Then edit `config.yml`: set a contact address in `data.sources.sec.user_agent`, the desired `research.universe.tickers`, and any `data.sources.rss.feeds`. Tickers are provider symbols (Yahoo Finance suffixes may be needed for international listings).
3. Start the database and application:

   ```powershell
   docker compose up --build -d
   ```

   The application container waits for PostgreSQL, runs Alembic migrations, executes one growth discovery run, and exits (exit code 1 if the run failed). The research run is started on request with `docker compose run --rm research`. The application has no scheduler: to run either daily, schedule `docker compose run --rm discover` or `docker compose run --rm research` with Windows Task Scheduler or cron.
4. Reports are written to `.\reports`. View application logs with `docker compose logs -f discover`.

For local development, create a Python 3.11+ virtual environment, install `pip install -e ".[dev]"`, start PostgreSQL, then run `alembic upgrade head` followed by `python main.py` (growth discovery, the default) or `python main.py research` from the repository root.

## Configuration

Secrets live only in `.env` (see `.env.example`): `DATABASE_URL`, `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `FMP_API_KEY`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Every other setting lives in the committed `config.yml`, grouped into `ai`, `research`, `data`, `discovery` and `app` sections; a run refuses to start if that file contains a secret or an unknown key. Set `STOCKLENS_CONFIG` to use another YAML file. Priority is: environment variables > `.env` > `config.yml` > built-in defaults, so an environment variable overrides the file for one run (for example `ANALYSIS_PROVIDER=ollama` or `TICKERS=NVDA,ABB`, comma-separated; the names are listed in `config.py` `YAML_PATHS`); docker compose uses this for `DATABASE_URL` and `OLLAMA_BASE_URL`. `data.sources.rss.feeds` is a list of RSS/Atom URLs. Those feeds are filtered for ticker mentions and old articles are excluded using `data.collection.news_max_age_days`. SEC EDGAR requests use the configured `data.sources.sec.user_agent` (set `SEC_USER_AGENT` in `.env` to keep your address out of the committed file). All HTTP requests have timeouts. Requests are not retried: a failed feed, filing lookup or company is recorded in the report, and the next scheduled run tries again. (The Anthropic SDK still retries connection errors, 429s and 5xx responses itself.)

`data.freshness.stale_data_hours` compares the latest financial-statement period returned by the provider with the current UTC time. The default 4,320 hours is 180 days; financial statements are naturally less frequent than market quotes. `data.freshness.market_data_stale_hours` separately flags quotes older than 72 hours. Provider-reported period dates, currency, and missing values are retained in each company snapshot.

## Growth stock discovery

`python main.py discover`, or plain `python main.py` (or `docker compose run --rm discover`), runs one discovery screen and exits; exit code 1 means the run failed. It shares no business code with the research pipeline: only the database, the base models and the step runner in `core/`. The nine steps are: discover companies per theme (FMP company screener), filter the universe (exchange, market cap, average dollar volume, theme match), collect fundamentals (FMP statements, SEC EDGAR verification), normalize them, calculate growth metrics, screen, score, rank and persist. When `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set, an optional last step sends a plain-text digest to the chat: counts per status, the top `discovery.notify.top_n` ranked candidates (score and data coverage) and the failed symbols. If Telegram fails, the run is marked partial; candidates are already saved by then.

- Every number comes from provider data and is calculated in Python with `Decimal`; missing values stay missing. No LLM is involved.
- Hard filters (`discovery.filters`) reject a company and store the reason. Soft preferences (`discovery.preferences`) are recorded per company but never reject it; negative earnings or free cash flow are not rejected.
- The growth score (0–100) has eight components: revenue growth 20, acceleration 10, earnings 15, profitability 15, free cash flow 15, financial health 15, dilution 5, consistency 5. Each blends an absolute threshold with the company's percentile in its theme (when the theme has at least `min_peer_group_size` scored peers). A company is scored only with at least `min_coverage` weighted data coverage, including revenue growth and financial health; otherwise it is stored as unscored with the reason. A separate quality score uses profitability, free cash flow and financial health. There is no valuation score yet.
- Each run stores its full configuration, a config fingerprint and the scoring version (`growth-v1`), so scores from different configurations are not mistaken for comparable ones. Ranks are a screening order for further research, not recommendations.
- One company failing (provider error, bad data) is recorded on that company and the run continues as partial.

Set `FMP_API_KEY` in `.env` and a real contact address in `SEC_USER_AGENT` (or set `discovery.providers.verification: none`). Themes, filters and weights live under `discovery` in `config.yml`; weights must sum to 100. Theme industries and sectors use FMP's names. To run it daily, schedule `docker compose run --rm discover` with cron or Windows Task Scheduler.

For coding agents, `.mcp.json` registers FMP's hosted MCP server (`fmp`) for Claude Code at the repository level. It reads the key from the `FMP_API_KEY` environment variable when Claude Code starts. Claude Code does not read `.env`, so export the variable in your shell first. The key is never written to the file. The MCP server is a development aid only; the application does not use it.

Limitations: the FMP free plan allows about 250 requests a day, and quarterly statements may need a paid plan (without them, acceleration falls back to annual data and trailing-twelve-month growth is unavailable). A run makes one screener request per theme industry (or sector), one profile request per discovered company and up to six statement requests per eligible company; `discovery.collection.batch_size` caps the companies fetched. SEC verification covers annual revenue only and depends on which XBRL tags a company uses. Theme matching by industry and keyword produces false positives and misses. Stock splits are inferred from diluted share counts, and acquisitions are flagged but organic growth is not estimated. Requests are not cached or retried.

## Persistence and operations

Alembic stores pipeline runs, company snapshots, source references, analysis results, and historical portfolio report payloads in PostgreSQL. Discovery runs are stored separately (`discovery_*` tables): runs with their configuration, companies, candidates with status and rejection reasons, themes, financial periods with provenance, metrics, and score components. The generated HTML is stored under `app.output.report_dir`; Telegram messages contain the report path and run coverage. The HTML report is local to the configured report volume—publish that directory through an authenticated file service if recipients need remote access.

Use an isolated database for integration tests:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://stocklens:stocklens@localhost:5432/stocklens_test"
pytest
```

Without `TEST_DATABASE_URL`, the PostgreSQL integration test is skipped. Unit tests use fake ports and do not call external services.
