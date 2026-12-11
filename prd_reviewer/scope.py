from typing import List, Optional

from prd_reviewer.llm import LLMClient, get_default_client, get_fast_model
from prd_reviewer.parser import ParsedPRD, parse_prd, verify_quote
from prd_reviewer.schema import Evidence, Finding


def check_scope(
    prd_text: str,
    *,
    parsed: Optional[ParsedPRD] = None,
    llm_client: Optional[LLMClient] = None,
    model: Optional[str] = None,
) -> List[Finding]:
    """Audit Scope and Non-Goals for missing boundaries, unbounded scope statements,
    and vacuous non-goals."""
    doc = parsed or parse_prd(prd_text)
    findings: List[Finding] = []

    scope_text = doc.get("scope")
    non_goals_text = doc.get("non_goals")

    if not scope_text:
        findings.append(
            Finding(
                criterion="scope",
                finding_type="missing_scope",
                severity="high",
                severity_source="code_fixed",
                evidence=[
                    Evidence(
                        quote="No Scope section found",
                        section="scope",
                        status="missing_section",
                    )
                ],
                issue="The PRD does not have a Scope section.",
                suggestion="Add an explicit Scope section specifying platforms, user segments, and deliverables.",
            )
        )

    if not non_goals_text:
        findings.append(
            Finding(
                criterion="scope",
                finding_type="missing_non_goals",
                severity="medium",
                severity_source="code_fixed",
                evidence=[
                    Evidence(
                        quote="No Non-Goals section found",
                        section="non_goals",
                        status="missing_section",
                    )
                ],
                issue="The PRD does not have a Non-Goals / Out-of-Scope section.",
                suggestion="Add a Non-Goals section listing plausible features or platforms deliberately excluded from this release.",
            )
        )

    if not scope_text and not non_goals_text:
        return findings

    prompt = f"""You are a Senior Product Manager auditing a PRD's Scope and Non-Goals sections.

## Scope
{scope_text or "(missing)"}

## Non-Goals
{non_goals_text or "(missing)"}

Check for TWO distinct scope defects:
1. "unbounded_scope_items": list any statements in the Scope section that are open-ended, catch-all, or lack clear boundaries (e.g., "support all platforms", "etc.", "and other improvements", "general UX enhancements", or vague deliverables without platform/tier/phase boundaries). Do NOT flag concrete, bounded deliverables.
2. "vacuous_non_goals": list any items in the Non-Goals section that are meaningless/tautological and do not exclude any real feature or trade-off (e.g., "we won't build bad things", "we won't crash", "we won't degrade security", "we won't make users unhappy"). Do NOT flag legitimate product exclusions (e.g., "No iOS support in v1", "No custom RBAC").

Return ONLY a JSON object with this exact schema:
{{
  "unbounded_scope_items": [
    {{"quote": "exact quote from Scope", "reason": "why this scope statement is unbounded"}}
  ],
  "vacuous_non_goals": [
    {{"quote": "exact quote from Non-Goals", "reason": "why this non-goal is vacuous"}}
  ]
}}
If none are found for a category, return an empty list []. No prose, no markdown fences."""

    client = llm_client or get_default_client()
    chosen_model = model or get_fast_model()

    try:
        result = client.complete_json(
            system_prompt="You are a Senior Product Manager. Return only a valid JSON object.",
            user_prompt=prompt,
            model=chosen_model,
            temperature=0.0,
        )
    except Exception as e:
        print(f"Warning: Scope model call failed: {e}")
        return findings

    if not isinstance(result, dict):
        print("Warning: Scope model did not return a JSON object.")
        return findings

    if scope_text:
        for item in result.get("unbounded_scope_items", []) or []:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote") or "").strip()
            ok, status = verify_quote(quote, scope_text)
            if not ok:
                continue
            reason = str(item.get("reason") or "Scope statement is open-ended without clear boundaries.").strip()
            findings.append(
                Finding(
                    criterion="scope",
                    finding_type="unbounded_scope",
                    severity="medium",
                    severity_source="code_rubric",
                    severity_key="unbounded_scope",
                    evidence=[Evidence(quote=quote, section="scope", status=status)],
                    issue=f"Unbounded scope statement: {reason}",
                    suggestion="Replace open-ended language with an enumerated list of supported platforms, tiers, and deliverables.",
                )
            )

    if non_goals_text:
        for item in result.get("vacuous_non_goals", []) or []:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote") or "").strip()
            ok, status = verify_quote(quote, non_goals_text)
            if not ok:
                continue
            reason = str(item.get("reason") or "Non-goal does not exclude real work or product trade-offs.").strip()
            findings.append(
                Finding(
                    criterion="scope",
                    finding_type="vacuous_non_goals",
                    severity="medium",
                    severity_source="code_rubric",
                    severity_key="vacuous_non_goals",
                    evidence=[Evidence(quote=quote, section="non_goals", status=status)],
                    issue=f"Vacuous non-goal: {reason}",
                    suggestion="Replace tautological statements with concrete features, platforms, or edge cases intentionally deferred.",
                )
            )

    return findings