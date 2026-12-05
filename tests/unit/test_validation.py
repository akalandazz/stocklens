import pytest

from research.models import (
    CompanyAnalysis,
    CompanyResult,
    CompanySnapshot,
    ResearchBundle,
    SourcedClaim,
    SourceReference,
)
from research.steps.validation import (
    AnalysisValidationError,
    validate_analysis,
    validate_portfolio_citations,
)


def _bundle() -> ResearchBundle:
    return ResearchBundle(
        snapshot=CompanySnapshot(
            ticker="TEST",
            company_name="Test Robotics",
            sources=[
                SourceReference(
                    id="facts",
                    url="https://example.com/facts",
                    title="Facts",
                    source_type="financial_data",
                )
            ],
        )
    )


def _analysis(source_id: str = "facts", ticker: str = "TEST") -> CompanyAnalysis:
    claim = [SourcedClaim(text="The company sells robotic systems.", source_ids=[source_id])]
    return CompanyAnalysis(
        ticker=ticker,
        company_name="Test Robotics",
        business_model=claim,
        robotics_exposure=claim,
        competitive_advantages=claim,
        growth_catalysts=claim,
        risks=claim,
        recent_developments=claim,
        sources=[],
    )


def test_validation_attaches_source_references() -> None:
    analysis = validate_analysis(_analysis(), _bundle())
    assert [source.id for source in analysis.sources] == ["facts"]


def test_validation_rejects_unknown_source_ids() -> None:
    with pytest.raises(AnalysisValidationError, match="unknown sources"):
        validate_analysis(_analysis("invented"), _bundle())


def test_validation_rejects_analysis_for_another_ticker() -> None:
    with pytest.raises(AnalysisValidationError, match="ticker"):
        validate_analysis(_analysis(ticker="OTHER"), _bundle())


def test_validation_rejects_model_generated_financial_metrics() -> None:
    analysis = _analysis()
    analysis.business_model = [SourcedClaim(text="Revenue grew 15%.", source_ids=["facts"])]
    with pytest.raises(AnalysisValidationError, match="financial metrics"):
        validate_analysis(analysis, _bundle())


def test_portfolio_citations_must_resolve_to_company_sources() -> None:
    claim = SourcedClaim(text="Evidence-based comparison.", source_ids=["missing"])
    with pytest.raises(ValueError, match="unknown sources"):
        validate_portfolio_citations([claim], [CompanyResult(ticker="A", status="completed")])
