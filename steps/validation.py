import re

from models import (
    CompanyAnalysis,
    CompanyResult,
    ResearchBundle,
    SourcedClaim,
    SourceReference,
)


class AnalysisValidationError(ValueError):
    """Raised when an analysis contains unsupported source references."""


def validate_qualitative_claims(claims: list[SourcedClaim], company_names: list[str]) -> None:
    numeric_pattern = re.compile(
        r"\d|[%$€£]|\b(?:percent(?:age)?|basis points?|bps|million|billion|trillion)\b",
        re.IGNORECASE,
    )
    for claim in claims:
        text = claim.text
        for company_name in company_names:
            if company_name:
                text = re.sub(re.escape(company_name), "", text, flags=re.IGNORECASE)
        if numeric_pattern.search(text):
            raise ValueError(
                "Analyst claims must not contain numeric or financial metrics; "
                "use the deterministic financial table instead"
            )


def validate_analysis(analysis: CompanyAnalysis, bundle: ResearchBundle) -> CompanyAnalysis:
    if analysis.ticker.casefold() != bundle.snapshot.ticker.casefold():
        raise AnalysisValidationError("Analysis ticker does not match the collected snapshot")
    if analysis.company_name.casefold() != bundle.snapshot.company_name.casefold():
        raise AnalysisValidationError("Analysis company name does not match the collected snapshot")
    known_source_ids = {source.id for source in bundle.snapshot.sources + bundle.filings}
    known_source_ids.update(item.source_id for item in bundle.news)
    if not known_source_ids:
        raise AnalysisValidationError("No source references were collected for this company")
    claims = (
        analysis.business_model
        + analysis.robotics_exposure
        + analysis.competitive_advantages
        + analysis.growth_catalysts
        + analysis.risks
        + analysis.recent_developments
    )
    required_sections = (
        "business_model",
        "robotics_exposure",
        "competitive_advantages",
        "growth_catalysts",
        "risks",
        "recent_developments",
    )
    missing_sections = [section for section in required_sections if not getattr(analysis, section)]
    if missing_sections:
        raise AnalysisValidationError(
            "Analysis is missing required coverage: " + ", ".join(missing_sections)
        )
    try:
        validate_qualitative_claims(claims, [analysis.company_name])
    except ValueError as exc:
        raise AnalysisValidationError(str(exc)) from exc
    for claim in claims:
        unknown = set(claim.source_ids) - known_source_ids
        if unknown:
            raise AnalysisValidationError(
                f"Analysis cites unknown sources for {analysis.ticker}: "
                f"{', '.join(sorted(unknown))}"
            )
    source_by_id = {source.id: source for source in bundle.snapshot.sources + bundle.filings}
    for item in bundle.news:
        source_by_id[item.source_id] = SourceReference(
            id=item.source_id,
            url=item.url,
            title=item.title,
            source_type="news",
            published_at=item.published_at,
        )
    source_records = list(source_by_id.values())
    return analysis.model_copy(update={"sources": source_records})


def validate_portfolio_citations(
    claims: list[SourcedClaim],
    results: list[CompanyResult],
) -> list[SourcedClaim]:
    known_source_ids: set[str] = set()
    for result in results:
        if result.snapshot:
            known_source_ids.update(source.id for source in result.snapshot.sources)
        if result.analysis:
            known_source_ids.update(source.id for source in result.analysis.sources)
    for claim in claims:
        unknown = set(claim.source_ids) - known_source_ids
        if unknown:
            raise ValueError(
                f"Portfolio assessment cites unknown sources: {', '.join(sorted(unknown))}"
            )
    validate_qualitative_claims(
        claims,
        [result.snapshot.company_name for result in results if result.snapshot is not None],
    )
    return claims
