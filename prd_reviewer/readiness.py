from typing import List, Optional

from prd_reviewer.llm import LLMClient, get_default_client, get_fast_model
from prd_reviewer.parser import ParsedPRD, parse_prd, verify_quote
from prd_reviewer.schema import Evidence, Finding

READINESS_SEVERITY_RUBRIC = {
    "weak_problem_evidence": "medium",
    "vague_persona": "low",
    "unacknowledged_dependency": "high",
    "missing_risk_mitigation": "medium",
    "missing_launch_criteria": "high",
}

READINESS_SUGGESTIONS = {
    "weak_problem_evidence": "Support the problem statement with quantitative data (analytics, support ticket volume, churn, or user research counts).",
    "vague_persona": "Define concrete user segments with roles, workflows, company size/tier, and frequency of pain.",
    "unacknowledged_dependency": "Name the owning team/system, integration contract or SLA, and fallback plan for every external dependency.",
    "missing_risk_mitigation": "Pair every identified risk with a concrete mitigation action, owner, and contingency plan.",
    "missing_launch_criteria": "Define explicit go/no-go launch gates and automated/manual rollback triggers before GA.",
}

REQUIRED_OPERATIONAL_SECTIONS = {
    "problem": ("medium", "Add a Problem Statement backed by user research or product telemetry."),
    "risks": ("medium", "Add a Risks & Mitigations section documenting key product and engineering risks."),
    "release": ("medium", "Add a Rollout & Release Plan with phased launch gates and rollback criteria."),
}


def check_readiness(
    prd_text: str,
    *,
    parsed: Optional[ParsedPRD] = None,
    llm_client: Optional[LLMClient] = None,
    model: Optional[str] = None,
) -> List[Finding]:
    """Audit operational & execution-readiness sections of a full PRD:
    Problem Statement, Target Users, Technical Architecture, Risks, and Release Plan."""
    doc = parsed or parse_prd(prd_text)
    findings: List[Finding] = []

    # 1. Deterministic checks for missing core operational sections
    for section_key, (severity, suggestion) in REQUIRED_OPERATIONAL_SECTIONS.items():
        if not doc.has(section_key):
            findings.append(
                Finding(
                    criterion="readiness",
                    finding_type=f"missing_{section_key}",
                    severity=severity,
                    severity_source="code_fixed",
                    severity_key=f"missing_{section_key}",
                    evidence=[
                        Evidence(
                            quote=f"No {section_key.replace('_', ' ').title()} section found",
                            section=section_key,
                            status="missing_section",
                        )
                    ],
                    issue=f"The PRD is missing a {section_key.replace('_', ' ').title()} section.",
                    suggestion=suggestion,
                )
            )

    review_block = doc.get_combined(["problem", "users", "technical", "risks", "release"])
    if not review_block:
        return findings

    prompt = f"""You are a VP of Product reviewing a PRD's execution-readiness sections.

{review_block}

Identify ONLY clear, material readiness gaps from this exact list of finding types:
1. "weak_problem_evidence" (section: "problem"): The Problem Statement makes broad claims ("users complain", "many customers want") with ZERO quantitative backing (no percentages, ticket counts, interview counts, churn figures, or telemetry).
2. "vague_persona" (section: "users"): Target Users / Personas are generic catch-alls ("all users", "everyone", "general consumers") without specific roles, usage patterns, or segment boundaries.
3. "unacknowledged_dependency" (section: "technical"): Technical Architecture relies on an upstream service, external vendor, team, or data migration without specifying an owner, readiness status, SLA, or fallback plan.
4. "missing_risk_mitigation" (section: "risks"): One or more listed risks have NO concrete mitigation plan or contingency action attached.
5. "missing_launch_criteria" (section: "release"): The Rollout / Release Plan lacks explicit go/no-go launch criteria or rollback triggers.

Return ONLY a JSON array of objects with this exact schema:
[
  {{
    "finding_type": "one of the 5 exact types above",
    "section": "problem | users | technical | risks | release",
    "quote": "exact verbatim quote from the PRD proving the gap",
    "issue": "one-sentence explanation of the specific readiness gap"
  }}
]
Only include genuine gaps that are clearly present. If a section is strong, emit nothing for it. Return [] if none. No prose, no markdown fences."""

    client = llm_client or get_default_client()
    chosen_model = model or get_fast_model()

    try:
        parsed_items = client.complete_json(
            system_prompt="You are a VP of Product auditing PRD execution readiness. Return only a valid JSON array.",
            user_prompt=prompt,
            model=chosen_model,
            temperature=0.0,
        )
    except Exception as e:
        print(f"Warning: Readiness model call failed: {e}")
        return findings

    if not isinstance(parsed_items, list):
        print("Warning: Readiness model did not return a list.")
        return findings

    for item in parsed_items:
        if not isinstance(item, dict):
            continue

        finding_type = str(item.get("finding_type") or "").strip()
        if finding_type not in READINESS_SEVERITY_RUBRIC:
            continue

        quote = str(item.get("quote") or "").strip()
        ok, status = verify_quote(quote, doc.raw_text)
        if not ok:
            continue

        section = str(item.get("section") or "readiness").strip().lower()
        findings.append(
            Finding(
                criterion="readiness",
                finding_type=finding_type,
                severity=READINESS_SEVERITY_RUBRIC[finding_type],
                severity_source="code_rubric",
                severity_key=finding_type,
                evidence=[Evidence(quote=quote, section=section, status=status)],
                issue=str(item.get("issue") or f"Readiness issue detected: {finding_type}.").strip(),
                suggestion=READINESS_SUGGESTIONS[finding_type],
                extensions={"section": section},
            )
        )

    return findings
