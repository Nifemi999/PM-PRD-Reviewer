from typing import List, Optional, Tuple

from prd_reviewer.llm import LLMClient, get_default_client, get_reasoning_model
from prd_reviewer.parser import ParsedPRD, parse_prd, resolve_canonical_name, verify_quote
from prd_reviewer.schema import Evidence, Finding

# Section-Pair Matrix -> Deterministic Severity
SECTION_PAIR_SEVERITY = {
    "metrics ↔ goals": "high",
    "metrics ↔ scope": "high",
    "metrics ↔ non_goals": "high",
    "business logic ↔ financial projections": "high",
    "scope ↔ requirements": "high",
    "non_goals ↔ requirements": "high",
    "technical ↔ requirements": "high",
    "technical ↔ scope": "high",
    "release ↔ scope": "medium",
    "timeline ↔ scope": "medium",
    "release ↔ requirements": "medium",
    "release ↔ risks": "medium",
    "problem ↔ users": "medium",
}


def _normalize_section_label(label: str) -> str:
    canonical = resolve_canonical_name(label)
    if canonical:
        return canonical
    return label.strip().lower()


def _lookup_pair_severity(section_a: str, section_b: str) -> Tuple[str, str, str, bool]:
    pair_key = f"{section_a} ↔ {section_b}"
    reverse_key = f"{section_b} ↔ {section_a}"

    if pair_key in SECTION_PAIR_SEVERITY:
        return SECTION_PAIR_SEVERITY[pair_key], "code_rubric", pair_key, False
    if reverse_key in SECTION_PAIR_SEVERITY:
        return SECTION_PAIR_SEVERITY[reverse_key], "code_rubric", reverse_key, False
    return "medium", "model_provisional", pair_key, True


def check_clarity(
    prd_text: str,
    *,
    parsed: Optional[ParsedPRD] = None,
    llm_client: Optional[LLMClient] = None,
    model: Optional[str] = None,
) -> List[Finding]:
    """Detect real cross-section contradictions across an entire PRD using paired
    quote verification and a deterministic section-pair severity matrix."""
    doc = parsed or parse_prd(prd_text)
    findings: List[Finding] = []

    if len(doc.raw_sections) < 2:
        return findings

    prompt = f"""You are a Staff Product Manager performing a cross-section consistency audit on a PRD.

Read the entire PRD carefully:
{doc.raw_text}

Systematically check these high-risk section pairs for DIRECT, FACTUAL contradictions:
1. Scope / Non-Goals vs. Requirements / Non-Functional Requirements (e.g., Non-Goals excludes a platform/feature that Requirements explicitly requires)
2. Scope / Non-Goals vs. Success Metrics / Goals (e.g., Metrics measure a platform/channel excluded from Scope)
3. Goals vs. Success Metrics (e.g., conflicting targets, definitions, or timeframes)
4. Technical Architecture vs. Requirements / Scope (e.g., architecture constraints or latency limits contradict requirement SLAs or platform support)
5. Release / Timeline vs. Scope / Requirements / Risks (e.g., launch date or rollout constraints contradict delivery scope)
6. Problem Statement vs. Target Users (e.g., problem describes one user segment while personas target a conflicting one)

Rules:
- ONLY report real, substantive contradictions where two sections make incompatible commitments (platforms, timelines, numbers, capabilities, eligibility, or technical constraints).
- Do NOT report minor wording synonyms (e.g., "dark colors" vs "dark mode theme" unless they truly conflict on behavior).
- For EVERY contradiction, copy BOTH exact verbatim quotes from the PRD.

Return ONLY a JSON array of objects with this exact schema:
[
  {{
    "section_a": "canonical section name (e.g. scope, non_goals, requirements, metrics, goals, technical, release, problem, users)",
    "section_b": "canonical section name",
    "quote_a": "exact verbatim quote from section_a",
    "quote_b": "exact verbatim quote from section_b",
    "issue": "clear explanation of the factual contradiction"
  }}
]
If there are NO contradictions, return an empty JSON array: []
No prose, no markdown fences."""

    client = llm_client or get_default_client()
    chosen_model = model or get_reasoning_model()

    try:
        parsed_items = client.complete_json(
            system_prompt="You are a Staff Product Manager auditing PRDs for factual contradictions. Return only a valid JSON array.",
            user_prompt=prompt,
            model=chosen_model,
            temperature=0.0,
        )
    except Exception as e:
        print(f"Warning: Clarity model call failed: {e}")
        return findings

    if isinstance(parsed_items, dict):
        # Gracefully tolerate single-object legacy responses
        if parsed_items.get("finding_type") == "none":
            return findings
        parsed_items = [parsed_items]

    if not isinstance(parsed_items, list):
        print("Warning: Clarity model did not return a list.")
        return findings

    for item in parsed_items:
        if not isinstance(item, dict):
            continue

        quote_a = str(item.get("quote_a") or "").strip()
        quote_b = str(item.get("quote_b") or "").strip()
        if not quote_a or not quote_b:
            continue

        a_ok, a_status = verify_quote(quote_a, doc.raw_text)
        b_ok, b_status = verify_quote(quote_b, doc.raw_text)
        if not (a_ok and b_ok):
            print(f"Warning: Fabrication detected in clarity finding; discarding unverified quote pair.")
            continue

        section_a = _normalize_section_label(str(item.get("section_a") or "unknown"))
        section_b = _normalize_section_label(str(item.get("section_b") or "unknown"))

        severity, source, pair_key, provisional = _lookup_pair_severity(section_a, section_b)

        findings.append(
            Finding(
                criterion="clarity",
                finding_type="contradiction",
                severity=severity,
                severity_source=source,
                severity_key=pair_key,
                evidence=[
                    Evidence(quote=quote_a, section=section_a, status=a_status),
                    Evidence(quote=quote_b, section=section_b, status=b_status),
                ],
                issue=str(item.get("issue") or "Contradiction found between PRD sections.").strip(),
                suggestion=f"Reconcile the conflicting commitments between {section_a} and {section_b}.",
                extensions={
                    "section_a": section_a,
                    "section_b": section_b,
                    "provisional": provisional,
                },
            )
        )

    return findings