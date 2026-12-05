from pathlib import Path
from uuid import uuid4

from renderers.html import HtmlReportRenderer, _safe_href
from research.models import (
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    PortfolioReport,
    SourcedClaim,
    SourceReference,
)


def test_html_report_escapes_claims_and_includes_financial_data(tmp_path) -> None:
    source = SourceReference(
        id="source-1",
        url="https://example.com/report",
        title="Company filing",
        source_type="filing",
    )
    claim = [SourcedClaim(text="<unsafe claim>", source_ids=[source.id])]
    snapshot = CompanySnapshot(
        ticker="TEST",
        company_name="Test Robotics",
        revenue=125.0,
        revenue_growth=0.25,
        sources=[source],
    )
    analysis = CompanyAnalysis(
        ticker="TEST",
        company_name="Test Robotics",
        business_model=claim,
        robotics_exposure=claim,
        competitive_advantages=claim,
        growth_catalysts=claim,
        risks=claim,
        recent_developments=claim,
        sources=[source],
    )
    report = PortfolioReport(
        run_id=uuid4(),
        investment_horizon="1-3",
        companies=[
            CompanyResult(
                ticker="TEST",
                snapshot=snapshot,
                analysis=analysis,
                status="completed",
            )
        ],
    )

    path = HtmlReportRenderer(str(tmp_path)).render(report)
    page = Path(path).read_text(encoding="utf-8")
    assert "&lt;unsafe claim&gt;" in page
    assert "<unsafe claim>" not in page
    assert "125.00" in page
    assert "source-1" in page


def test_non_http_source_links_are_neutralised() -> None:
    assert _safe_href("javascript:alert(1)") == "#"
    assert _safe_href("data:text/html,x") == "#"
    assert _safe_href('https://example.com/?a=1&b="x"') == (
        "https://example.com/?a=1&amp;b=&quot;x&quot;"
    )
