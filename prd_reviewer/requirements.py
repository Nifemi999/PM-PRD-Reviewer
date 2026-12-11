import os
import json
from typing import List
from openai import OpenAI
from dotenv import load_dotenv
from prd_reviewer.schema import Finding, Evidence
from prd_reviewer.metrics_helpers import extract_section


load_dotenv()

client = OpenAI(
    api_key=os.environ.get("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

# Priority x Testability Grade -> Severity (unchanged)
SEVERITY_MATRIX = {
    "P0": {"weak": "high", "untestable": "high"},
    "P1": {"weak": "high", "untestable": "high"},
    "P2": {"weak": "medium", "untestable": "high"},
    "P3": {"weak": "low", "untestable": "medium"},
    "none": {"weak": "medium", "untestable": "high"},
}

def _validate_req_item(item: dict) -> bool:
    """Schema validation — the strict job."""
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("text"), str) or not item["text"].strip():
        return False
    if item.get("priority") not in ("P0", "P1", "P2", "P3", "none"):
        return False
    if item.get("grade") not in ("testable", "weak", "untestable", "missing_ac"):
        return False
    return True

def check_requirements(prd_text: str) -> List[Finding]:
    findings = []

    req_text = extract_section(prd_text, ["Requirements"])
    if not req_text:
        findings.append(Finding(
            criterion="requirements",
            finding_type="missing_section",
            severity="high",
            severity_source="code_fixed",
            evidence=[Evidence(quote="No Requirements section found")],
            issue="The PRD does not have a Requirements section.",
            suggestion="Add a section with clear requirements."
        ))
        return findings

    prompt = f"""
    You are a senior QA Engineer reviewing a PRD's Requirements section.

    Requirements section:
    {req_text}

    Extract every distinct requirement into a JSON list. Each item must have exactly these fields:
      - "text": the requirement text, verbatim from the section
      - "priority": one of "P0", "P1", "P2", "P3", or "none". 
        Infer from explicit markers (P0, Critical, Phase 1, Must-have, etc.).
        If no priority is stated or clearly implied, use "none".
      - "grade": one of "testable", "weak", "untestable", "missing_ac", defined as:
          * "missing_ac" = the requirement contains NO acceptance criterion attached to it.
            It says WHAT to build, not HOW to know it works.
            Example: "Add a toggle in Settings" → missing_ac
          * "weak" = an acceptance criterion IS attached, but it lacks a measurable threshold.
            Example: "Toggle should be fast" → weak
          * "untestable" = an acceptance criterion is attached, but there is no observable outcome.
            Example: "Toggle should feel smooth" → untestable
          * "testable" = an acceptance criterion is attached with an observable outcome AND a threshold.
            Example: "Toggle switches theme within 100ms" → testable
      - "reason": a one-sentence justification for the grade.

    Return ONLY a JSON array. No prose, no markdown fences.

    Example format:
    [
      {{"text": "Add a toggle in Settings.", "priority": "none", "grade": "missing_ac", "reason": "States what to build, not how to verify it."}},
      {{"text": "Toggle switches theme within 100ms.", "priority": "P1", "grade": "testable", "reason": "Observable outcome with threshold."}}
    ]
    """

    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {"role": "system", "content": "You are a QA Engineer. Return only a JSON array."},
                {"role": "user", "content": prompt}
            ],
            temperature=0,
        )
        raw_text = response.choices[0].message.content.strip()
        if raw_text.startswith("```json"):
            raw_text = raw_text[7:-3].strip()
        elif raw_text.startswith("```"):
            raw_text = raw_text[3:-3].strip()

        parsed = json.loads(raw_text)
        if not isinstance(parsed, list):
            print("Warning: Requirements model did not return a list.")
            return findings

    except Exception as e:
        print(f"Warning: Requirements model call failed: {e}")
        return findings

    for idx, item in enumerate(parsed):
        if not _validate_req_item(item):
            print(f"Warning: Discarding malformed requirement item: {item}")
            continue

        req_id = f"R{idx + 1}"
        priority = item["priority"]
        grade = item["grade"]
        text = item["text"]
        reason = item.get("reason", "")

        # 1. Missing priority
        if priority == "none":
            findings.append(Finding(
                criterion="requirements",
                finding_type="missing_priority",
                severity="high",
                severity_source="code_fixed",
                evidence=[Evidence(quote=text)],
                issue="This requirement has no priority marker.",
                suggestion="Add a priority (P0-P3) so engineers know what is a launch blocker.",
                extensions={"requirement_id": req_id}
            ))

        # 2. Missing acceptance criteria
        if grade == "missing_ac":
            findings.append(Finding(
                criterion="requirements",
                finding_type="missing_ac",
                severity="high",
                severity_source="code_fixed",
                evidence=[Evidence(quote=text)],
                issue="This requirement has no acceptance criteria attached.",
                suggestion="Add an acceptance criterion (e.g., Given/When/Then with a threshold).",
                extensions={"requirement_id": req_id}
            ))

        # 3. Weak or untestable AC — severity from matrix
        elif grade in ("weak", "untestable"):
            severity = SEVERITY_MATRIX.get(priority, SEVERITY_MATRIX["none"]).get(grade, "medium")
            findings.append(Finding(
                criterion="requirements",
                finding_type=f"{grade}_ac",
                severity=severity,
                severity_source="code_keyed",
                severity_key=f"priority:{priority}, grade:{grade}",
                evidence=[Evidence(quote=text)],
                issue=f"Requirement is {grade}. {reason}",
                suggestion="Add a measurable threshold and observable outcome.",
                extensions={"requirement_id": req_id, "priority": priority, "grade": grade}
            ))

    return findings