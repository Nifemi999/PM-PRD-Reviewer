import os
import json
from typing import List
from openai import OpenAI
from dotenv import load_dotenv
from prd_reviewer.schema import Finding, Evidence
from prd_reviewer.metrics import extract_section

load_dotenv()

client = OpenAI(
    api_key=os.environ.get("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

# The Declared Rubric: Priority x Testability Grade -> Severity
SEVERITY_MATRIX = {
    "P0": {"weak": "high", "untestable": "high"},
    "P1": {"weak": "high", "untestable": "high"},
    "P2": {"weak": "medium", "untestable": "high"},
    "P3": {"weak": "low", "untestable": "medium"},
    "unknown": {"weak": "medium", "untestable": "high"}
}

def check_requirements(prd_text: str) -> List[Finding]:
    findings = []
    
    # --- PART 1: CODE CHECKS ---
    req_text = extract_section(prd_text, ["Requirements"])
    if not req_text:
        findings.append(Finding(
            criterion="requirements", finding_type="missing_section", severity="high",
            severity_source="code_fixed", evidence=[Evidence(quote="No Requirements section found")],
            issue="The PRD does not have a Requirements section.", suggestion="Add a section with clear requirements."
        ))
        return findings

    # Split into bullet points
    lines = [line.strip() for line in req_text.split('\n') if line.strip().startswith('-')]
    
    for i, line in enumerate(lines):
        req_id = f"R{i+1}"
        # 1. Check for priority (e.g., [P0], (P1), P2:)
        import re
        priority_match = re.search(r'\[?(P[0-3])\]?', line, re.IGNORECASE)
        
        if not priority_match:
            # Missing priority (we locked this as a high severity finding)
            findings.append(Finding(
                criterion="requirements", finding_type="missing_priority", severity="high",
                severity_source="code_fixed", evidence=[Evidence(quote=line)],
                issue="This requirement does not have a priority marker (P0, P1, etc.).",
                suggestion="Add a priority to help engineers know what is a launch blocker.",
                extensions={"requirement_id": req_id}
            ))
            priority = "unknown"
        else:
            priority = priority_match.group(1).upper()

        # --- PART 2: MODEL CHECK (Testability) ---
        prompt = f"""
        You are a QA Engineer. Grade the testability of this requirement:
        "{line}"
        
        Grades:
        - "testable": names an observable outcome AND a threshold (e.g., "downloads CSV within 2s").
        - "weak": names an outcome but NO threshold (e.g., "is fast").
        - "untestable": NO observable outcome (e.g., "feels smooth").
        
        Return EXACTLY this JSON format and nothing else:
        {{"grade": "testable|weak|untestable", "reason": "short explanation"}}
        """
        
        try:
            response = client.chat.completions.create(
                model="openai/gpt-oss-20b",
                messages=[
                    {"role": "system", "content": "You are a QA Engineer. Return only JSON."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0,
            )
            raw_text = response.choices[0].message.content.strip()
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:-3].strip()
            
            result = json.loads(raw_text)
            grade = result.get("grade", "testable")
            
            # If it's weak or untestable, we create a finding!
            if grade in ["weak", "untestable"]:
                # Code assigns severity based on our matrix!
                assigned_severity = SEVERITY_MATRIX.get(priority, SEVERITY_MATRIX["unknown"]).get(grade, "medium")
                
                findings.append(Finding(
                    criterion="requirements",
                    finding_type=f"{grade}_ac",
                    severity=assigned_severity,
                    severity_source="code_keyed",
                    severity_key=f"priority:{priority}, grade:{grade}",
                    evidence=[Evidence(quote=line)],
                    issue=f"Requirement is {grade}. {result.get('reason', '')}",
                    suggestion="Add a measurable threshold and observable outcome.",
                    extensions={"requirement_id": req_id, "priority": priority, "grade": grade}
                ))
                
        except Exception as e:
            print(f"Warning: Model failed grading requirement '{req_id}': {e}")

    return findings