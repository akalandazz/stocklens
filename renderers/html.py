import html
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from interfaces import ReportRenderer
from models import CompanyResult, PortfolioReport, SourcedClaim


def _safe_href(url: str) -> str:
    """Escape a link target and neutralise non-http(s) schemes such as javascript:."""
    if urlsplit(url).scheme.lower() not in {"http", "https"}:
        return "#"
    return html.escape(url, quote=True)


def _date_or_unavailable(value: datetime | None) -> str:
    return value.date().isoformat() if value is not None else "unavailable"


def _claims(items: list[SourcedClaim]) -> str:
    if not items:
        return "<p>No sourced claims available.</p>"
    entries = []
    for item in items:
        citations = ", ".join(html.escape(source_id) for source_id in item.source_ids)
        entries.append(f"<li>{html.escape(item.text)} <small>[{citations}]</small></li>")
    return "<ul>" + "".join(entries) + "</ul>"


def _company(result: CompanyResult) -> str:
    ticker = html.escape(result.ticker)
    snapshot = result.snapshot
    if result.error:
        details = "<p>No financial snapshot was collected.</p>"
        if snapshot is not None:
            stale = " — STALE FINANCIAL DATA" if snapshot.stale else ""
            if snapshot.market_data_stale:
                stale += " — STALE MARKET DATA"
            missing = (
                "<p><strong>Missing data:</strong> "
                + html.escape(", ".join(snapshot.missing_fields))
                + "</p>"
                if snapshot.missing_fields
                else ""
            )
            sources = "".join(
                f"<li><code>{html.escape(source.id)}</code> — "
                f'<a href="{_safe_href(source.url)}" rel="noopener noreferrer">'
                f"{html.escape(source.title)}</a></li>"
                for source in snapshot.sources
            )
            market_date = (
                snapshot.market_data_as_of.date().isoformat()
                if snapshot.market_data_as_of
                else "unavailable"
            )
            details = (
                f"<p>Financial data as of {_date_or_unavailable(snapshot.as_of)}; "
                f"market data as of {market_date}{stale}.</p>"
                f"{missing}<h3>Collected sources</h3><ul>{sources}</ul>"
            )
        return (
            f"<section><h2>{ticker} — analysis unavailable</h2>"
            f"<p>{html.escape(result.error)}</p>{details}</section>"
        )
    analysis = result.analysis
    if snapshot is None or analysis is None:
        return f"<section><h2>{ticker}</h2><p>Incomplete company data.</p></section>"

    def metric(name: str, value: float | None, suffix: str = "") -> str:
        if value is None:
            return f"<tr><th>{name}</th><td>Unavailable</td></tr>"
        return f"<tr><th>{name}</th><td>{value:,.2f}{suffix}</td></tr>"

    metrics = "".join(
        [
            metric("Revenue", snapshot.revenue, f" {snapshot.currency or ''}"),
            metric("Share price", snapshot.price, f" {snapshot.currency or ''}"),
            metric(
                "Revenue growth",
                snapshot.revenue_growth * 100 if snapshot.revenue_growth is not None else None,
                "%",
            ),
            metric(
                "Gross margin",
                snapshot.gross_margin * 100 if snapshot.gross_margin is not None else None,
                "%",
            ),
            metric(
                "Operating margin",
                snapshot.operating_margin * 100 if snapshot.operating_margin is not None else None,
                "%",
            ),
            metric("Free cash flow", snapshot.free_cash_flow, f" {snapshot.currency or ''}"),
            metric("Total debt", snapshot.total_debt, f" {snapshot.currency or ''}"),
            metric("Cash", snapshot.cash, f" {snapshot.currency or ''}"),
            metric("Market capitalization", snapshot.market_cap, f" {snapshot.currency or ''}"),
            metric("P/E", snapshot.pe_ratio),
            metric("Enterprise value / sales", snapshot.ev_to_sales),
        ]
    )
    stale = " — STALE FINANCIAL DATA" if snapshot.stale else ""
    if snapshot.market_data_stale:
        stale += " — STALE MARKET DATA"
    market_date = (
        snapshot.market_data_as_of.date().isoformat()
        if snapshot.market_data_as_of
        else "unavailable"
    )
    sections = [
        ("Business model", analysis.business_model),
        ("Robotics / Physical AI exposure", analysis.robotics_exposure),
        ("Competitive advantages", analysis.competitive_advantages),
        ("Growth catalysts", analysis.growth_catalysts),
        ("Risks", analysis.risks),
        ("Recent developments", analysis.recent_developments),
    ]
    body = "".join(f"<h3>{title}</h3>{_claims(claims)}" for title, claims in sections)
    sources = "".join(
        f"<li><code>{html.escape(source.id)}</code> — "
        f'<a href="{_safe_href(source.url)}" rel="noopener noreferrer">'
        f"{html.escape(source.title)}</a></li>"
        for source in analysis.sources
    )
    missing = (
        "<p><strong>Missing data:</strong> "
        + html.escape(", ".join(snapshot.missing_fields))
        + "</p>"
        if snapshot.missing_fields
        else ""
    )
    limitations = (
        "<p><strong>Analysis limitations:</strong> "
        + html.escape("; ".join(analysis.limitations))
        + "</p>"
        if analysis.limitations
        else ""
    )
    return (
        f"<section><h2>{ticker}: {html.escape(snapshot.company_name)}{stale}</h2>"
        f"<p>Financial data as of {_date_or_unavailable(snapshot.as_of)}; "
        f"market data as of {market_date}</p>{missing}"
        f"<table>{metrics}</table>{body}{limitations}<h3>Sources</h3><ul>{sources}</ul></section>"
    )


class HtmlReportRenderer(ReportRenderer):
    def __init__(self, report_dir: str) -> None:
        self._report_dir = Path(report_dir)

    def render(self, report: PortfolioReport) -> str:
        self._report_dir.mkdir(parents=True, exist_ok=True)
        path = (
            self._report_dir
            / f"research-{report.generated_at.astimezone(UTC):%Y%m%dT%H%M%SZ}-{report.run_id}.html"
        )
        ticker_list = ", ".join(html.escape(result.ticker) for result in report.companies)
        comparisons = _claims(report.comparative_assessment)
        caveats = "".join(f"<li>{html.escape(item)}</li>" for item in report.caveats)
        companies = "".join(_company(result) for result in report.companies)
        page = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StockLens Research — {report.generated_at:%Y-%m-%d}</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:1000px;margin:2rem auto;
padding:0 1rem;color:#17212b}}
section{{border-top:1px solid #ccd4dc;padding:1rem 0}}
h1{{font-size:2.25rem;line-height:1.15;margin:0 0 .5rem}}
h2{{font-size:1.5rem;line-height:1.25}}
h3{{font-size:1.125rem;margin-top:1.5rem}}
table{{border-collapse:collapse}}
th,td{{text-align:left;padding:.3rem .8rem;border-bottom:1px solid #eee}}
small{{color:#53677a}}.notice{{background:#fff5d6;padding:.8rem}}
</style></head>
<body><header><h1>Robotics &amp; Physical AI Research</h1>
<p>Generated {report.generated_at:%Y-%m-%d %H:%M UTC} · Horizon:
{html.escape(report.investment_horizon)} years</p>
<p>Universe: {ticker_list}</p></header>
<div class="notice">Research for informational purposes only; not investment advice.
Financial figures are provider-reported and may be incomplete or delayed.
No fixed-budget allocation is implied.</div>
<section><h2>Comparative assessment</h2>{comparisons}
<h3>Coverage and caveats</h3><ul>{caveats}</ul></section>{companies}
</body></html>"""
        path.write_text(page, encoding="utf-8")
        return str(path.resolve())
