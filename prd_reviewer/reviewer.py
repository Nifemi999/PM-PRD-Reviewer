from typing import Callable, Dict, Iterable, List, Optional, Tuple

from prd_reviewer.clarity import check_clarity
from prd_reviewer.llm import LLMClient
from prd_reviewer.metrics import check_metrics
from prd_reviewer.parser import normalize_text, parse_prd
from prd_reviewer.readiness import check_readiness
from prd_reviewer.requirements import check_requirements
from prd_reviewer.schema import Finding, ReviewOutput
from prd_reviewer.scope import check_scope

ALL_CRITERIA: Tuple[str, ...] = ("scope", "metrics", "requirements", "clarity", "readiness")

_PIPELINE_REGISTRY: Dict[str, Callable[..., List[Finding]]] = {
    "scope": check_scope,
    "metrics": check_metrics,
    "requirements": check_requirements,
    "clarity": check_clarity,
    "readiness": check_readiness,
}

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _deduplicate_findings(
    findings: List[Finding], *, deduplicate_cross_criterion: bool = False
) -> List[Finding]:
    seen_exact = set()
    seen_pairs = set()
    unique: List[Finding] = []

    for finding in findings:
        norm_quotes = tuple(sorted(normalize_text(ev.quote) for ev in finding.evidence if ev.quote))
        exact_key = (finding.criterion, finding.finding_type, norm_quotes)
        if exact_key in seen_exact:
            continue

        if deduplicate_cross_criterion and len(norm_quotes) >= 2:
            if norm_quotes in seen_pairs:
                continue
            seen_pairs.add(norm_quotes)

        seen_exact.add(exact_key)
        unique.append(finding)

    return unique


def review_prd(
    prd_text: str,
    *,
    prd_id: str = "prd",
    criteria: Optional[Iterable[str]] = None,
    llm_client: Optional[LLMClient] = None,
    deduplicate_cross_criterion: bool = False,
) -> ReviewOutput:
    """Run all (or selected) review pipelines against a Markdown PRD using a single
    shared parse pass and cross-section scope context."""
    parsed = parse_prd(prd_text)
    selected = list(criteria) if criteria is not None else list(ALL_CRITERIA)

    unknown = [c for c in selected if c not in _PIPELINE_REGISTRY]
    if unknown:
        raise ValueError(f"Unknown review criteria: {unknown}. Valid options: {list(ALL_CRITERIA)}")

    all_findings: List[Finding] = []
    for criterion in selected:
        checker = _PIPELINE_REGISTRY[criterion]
        criterion_findings = checker(prd_text, parsed=parsed, llm_client=llm_client)
        all_findings.extend(criterion_findings)

    deduped = _deduplicate_findings(
        all_findings, deduplicate_cross_criterion=deduplicate_cross_criterion
    )
    deduped.sort(key=lambda f: (_SEVERITY_ORDER.get(f.severity, 9), f.criterion, f.finding_type))

    return ReviewOutput(
        prd_id=prd_id,
        findings=deduped,
        metadata={
            "title": parsed.title,
            "sections_found": sorted(parsed.sections.keys()),
            "section_count": len(parsed.raw_sections),
            "criteria_run": selected,
        },
    )


def format_markdown_report(review: ReviewOutput) -> str:
    """Render a ReviewOutput as a clean, PM-friendly Markdown review report."""
    counts = review.summary_counts()
    title = review.metadata.get("title") or review.prd_id
    lines = [
        f"# PRD Review: {title}",
        "",
        f"**PRD ID:** `{review.prd_id}`  ",
        f"**Findings:** {counts['total']} total "
        f"({counts['high']} high, {counts['medium']} medium, {counts['low']} low)",
        "",
    ]

    if not review.findings:
        lines.append("No material issues detected across the evaluated criteria.")
        return "\n".join(lines)

    by_criterion: Dict[str, List[Finding]] = {}
    for finding in review.findings:
        by_criterion.setdefault(finding.criterion, []).append(finding)

    for criterion in ALL_CRITERIA:
        items = by_criterion.get(criterion)
        if not items:
            continue
        lines.append(f"## {criterion.title()} ({len(items)})")
        lines.append("")
        for f in items:
            sev_badge = f.severity.upper()
            lines.append(f"- **[{sev_badge}] `{f.finding_type}`** — {f.issue}")
            for ev in f.evidence:
                sec_prefix = f"[{ev.section}] " if ev.section else ""
                lines.append(f"  - *Evidence ({ev.status}):* {sec_prefix}\"{ev.quote}\"")
            if f.suggestion:
                lines.append(f"  - *Suggestion:* {f.suggestion}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
