from typing import Any, List, Optional

from prd_reviewer.llm import LLMClient, get_default_client, get_fast_model
from prd_reviewer.parser import ParsedPRD, parse_prd, verify_quote
from prd_reviewer.schema import Evidence, Finding

# Priority x Testability Grade -> Severity
SEVERITY_MATRIX = {
    "P0": {"weak": "high", "untestable": "high"},
    "P1": {"weak": "high", "untestable": "high"},
    "P2": {"weak": "medium", "untestable": "high"},
    "P3": {"weak": "low", "untestable": "medium"},
    "none": {"weak": "medium", "untestable": "high"},
}


def _validate_req_item(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("text"), str) or not item["text"].strip():
        return False
    if item.get("priority") not in ("P0", "P1", "P2", "P3", "none"):
        return False
    if item.get("grade") not in ("testable", "weak", "untestable", "missing_ac"):
        return False
    return True


def check_requirements(
    prd_text: str,
    *,
    parsed: Optional[ParsedPRD] = None,
    llm_client: Optional[LLMClient] = None,
    model: Optional[str] = None,
) -> List[Finding]:
    """Audit Functional and Non-Functional Requirements for priority markers,
    acceptance-criteria testability, and alignment with Scope / Non-Goals."""
    doc = parsed or parse_prd(prd_text)
    findings: List[Finding] = []

    req_text = doc.get("requirements")
    nfr_text = doc.get("non_functional")

    if not req_text and not nfr_text:
        findings.append(
            Finding(
                criterion="requirements",
                finding_type="missing_section",
                severity="high",
                severity_source="code_fixed",
                evidence=[
                    Evidence(
                        quote="No Requirements section found",
                        section="requirements",
                        status="missing_section",
                    )
                ],
                issue="The PRD does not have a Requirements section.",
                suggestion="Add a Requirements section with prioritized items (P0–P3) and testable acceptance criteria.",
            )
        )
        return findings

    req_block = doc.get_combined(["requirements", "non_functional"])
    scope_context = doc.scope_context()
    scope_prompt_block = (
        f"\n\nScope & Non-Goals Context (use ONLY to detect if a requirement asks to build something explicitly excluded):\n{scope_context}"
        if scope_context
        else ""
    )

    prompt = f"""You are a Senior QA Engineer auditing a PRD's Requirements sections.

{req_block}{scope_prompt_block}

Extract EVERY distinct requirement (functional and non-functional) into a JSON array.
Each element must have these exact fields:
- "text": verbatim requirement text from the PRD (include its attached acceptance criterion if present on the same requirement block)
- "priority": one of "P0", "P1", "P2", "P3", or "none". Infer from explicit markers ([P0], P1, Must-Have, Critical, etc.). If no priority is stated, use "none".
- "grade": one of "testable", "weak", "untestable", "missing_ac":
    * "missing_ac" = states WHAT to build with NO acceptance criterion / verification condition attached.
    * "weak" = an acceptance criterion IS attached, but lacks a measurable threshold or concrete boundary (e.g., "should be fast", "changes to dark colors", "handles high load").
    * "untestable" = an acceptance criterion is attached, but relies on subjective/unobservable qualities (e.g., "feels intuitive", "looks clean and delightful", "smooth experience").
    * "testable" = has both an observable outcome AND a concrete, verifiable threshold or exact pass/fail condition (e.g., "switches theme in <100ms", "returns HTTP 429 after 60 req/min", "clicking Save persists state and displays toast").
- "reason": one-sentence justification for the grade.
- "out_of_scope": boolean — true ONLY if this requirement directly asks to build a feature/platform explicitly listed in Non-Goals or excluded by Scope.
- "scope_conflict_quote": verbatim quote from Scope or Non-Goals that excludes this requirement (empty string "" if out_of_scope is false).
- "scope_conflict_reason": one-sentence explanation if out_of_scope is true, otherwise "".

Return ONLY a JSON array. No prose, no markdown fences."""

    client = llm_client or get_default_client()
    chosen_model = model or get_fast_model()

    try:
        parsed_items = client.complete_json(
            system_prompt="You are a Senior QA Engineer. Return only a valid JSON array.",
            user_prompt=prompt,
            model=chosen_model,
            temperature=0.0,
        )
    except Exception as e:
        print(f"Warning: Requirements model call failed: {e}")
        return findings

    if not isinstance(parsed_items, list):
        print("Warning: Requirements model did not return a list.")
        return findings

    for idx, item in enumerate(parsed_items):
        if not _validate_req_item(item):
            print(f"Warning: Discarding malformed requirement item: {item}")
            continue

        text = item["text"].strip()
        is_valid_quote, quote_status = verify_quote(text, doc.raw_text)
        if not is_valid_quote:
            print(f"Warning: Discarding requirement with unverified quote: {text}")
            continue

        req_id = f"R{idx + 1}"
        priority = item["priority"]
        grade = item["grade"]
        reason = str(item.get("reason") or "").strip()

        # 1. Missing priority
        if priority == "none":
            findings.append(
                Finding(
                    criterion="requirements",
                    finding_type="missing_priority",
                    severity="high",
                    severity_source="code_fixed",
                    evidence=[Evidence(quote=text, section="requirements", status=quote_status)],
                    issue="This requirement has no priority marker.",
                    suggestion="Assign a priority (P0–P3) so engineering knows what blocks launch.",
                    extensions={"requirement_id": req_id},
                )
            )

        # 2. Missing acceptance criteria
        if grade == "missing_ac":
            findings.append(
                Finding(
                    criterion="requirements",
                    finding_type="missing_ac",
                    severity="high",
                    severity_source="code_fixed",
                    evidence=[Evidence(quote=text, section="requirements", status=quote_status)],
                    issue=f"This requirement has no acceptance criteria attached. {reason}".strip(),
                    suggestion="Add a verifiable acceptance criterion (e.g., Given/When/Then with a concrete threshold).",
                    extensions={"requirement_id": req_id, "priority": priority},
                )
            )
        # 3. Weak or untestable AC — severity from Priority x Grade matrix
        elif grade in ("weak", "untestable"):
            severity = SEVERITY_MATRIX.get(priority, SEVERITY_MATRIX["none"]).get(grade, "medium")
            findings.append(
                Finding(
                    criterion="requirements",
                    finding_type=f"{grade}_ac",
                    severity=severity,
                    severity_source="code_keyed",
                    severity_key=f"priority:{priority}, grade:{grade}",
                    evidence=[Evidence(quote=text, section="requirements", status=quote_status)],
                    issue=f"Requirement is {grade}. {reason}".strip(),
                    suggestion="Specify an observable pass/fail outcome and a measurable threshold.",
                    extensions={"requirement_id": req_id, "priority": priority, "grade": grade},
                )
            )

        # 4. Cross-criterion check: requirement violates Non-Goals / Scope boundary
        if item.get("out_of_scope") is True and scope_context:
            scope_quote = str(item.get("scope_conflict_quote") or "").strip()
            scope_ok, scope_status = verify_quote(scope_quote, scope_context)
            if scope_ok:
                conflict_reason = str(
                    item.get("scope_conflict_reason")
                    or "Requirement specifies work explicitly excluded in Scope/Non-Goals."
                ).strip()
                findings.append(
                    Finding(
                        criterion="requirements",
                        finding_type="out_of_scope_requirement",
                        severity="high",
                        severity_source="code_rubric",
                        severity_key="non_goals ↔ requirements",
                        evidence=[
                            Evidence(quote=text, section="requirements", status=quote_status),
                            Evidence(quote=scope_quote, section="non_goals", status=scope_status),
                        ],
                        issue=f"Requirement conflicts with Scope/Non-Goals: {conflict_reason}",
                        suggestion="Remove the out-of-scope requirement or explicitly move it into Scope.",
                        extensions={"requirement_id": req_id, "priority": priority},
                    )
                )

    return findings