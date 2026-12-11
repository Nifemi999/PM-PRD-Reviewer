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

def _validate_metric_item(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("metric"), str) or not item["metric"].strip():
        return False
    for field in ("baseline", "target", "timeframe", "guardrail"):
        if field not in item:
            return False
    return True

def check_metrics(prd_text: str) -> List[Finding]:
    findings = []

    metrics_text = extract_section(prd_text, ["Goals", "Metrics", "Success Metrics"])
    if not metrics_text:
        findings.append(Finding(
            criterion="metrics", finding_type="missing_section", severity="high",
            severity_source="code_fixed", evidence=[Evidence(quote="No metrics section found")],
            issue="The PRD does not have a Goals or Metrics section."
        ))
        return findings

    prompt = f"""
    You are a senior Product Manager reviewing the Goals/Metrics section of a PRD.

    Metrics section:
    {metrics_text}

    Extract every metric into a JSON list. Each item must have exactly these fields:
      - "metric": the metric name
      - "baseline": the current value stated, or null if no baseline is given
      - "target": the target value stated, or null if no target is given
      - "timeframe": the timeframe stated, or null
      - "guardrail": a metric that must not regress, or null if not stated
      - "suspicion": "none", "low", "medium", or "high" based on whether the target looks plausible.

    Return ONLY a JSON array. No prose, no markdown fences.

    Example:
    [
      {{
        "metric": "user retention", "baseline": "40%", "target": "55%", "timeframe": "by Q3", "guardrail": "NPS >= 30", "suspicion": "none"
      }}
    ]
    """

    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {"role": "system", "content": "You are a Product Manager. Return only a JSON array."},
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
            print("Warning: Metrics model did not return a list.")
            return findings
    except Exception as e:
        print(f"Warning: Metrics model call failed: {e}")
        return findings

    for idx, item in enumerate(parsed):
        if not _validate_metric_item(item):
            print(f"Warning: Discarding malformed metric item: {item}")
            continue

        metric_id = f"M{idx + 1}"
        metric_name = item["metric"]
        missing = [f for f in ("baseline", "target", "timeframe", "guardrail") if item.get(f) is None]

        if missing:
            findings.append(Finding(
                criterion="metrics", finding_type="incomplete_metric", severity="high",
                severity_source="code_fixed", evidence=[Evidence(quote=f"Metric: {metric_name}")],
                issue=f"Metric '{metric_name}' is missing: {', '.join(missing)}.",
                suggestion=f"State the {', '.join(missing)} for this metric.",
                extensions={"metric_id": metric_id, "missing_fields": missing}
            ))

        suspicion = item.get("suspicion", "none")
        if suspicion in ("medium", "high"):
            findings.append(Finding(
                criterion="metrics", finding_type="suspicious_metric_value", severity="medium",
                severity_source="code_keyed", severity_key=f"suspicion:{suspicion}",
                evidence=[Evidence(quote=f"Metric: {metric_name} — target: {item.get('target')}, timeframe: {item.get('timeframe')}")],
                issue=f"Metric '{metric_name}' has an implausible target for the stated timeframe (suspicion: {suspicion}). Verify against real data.",
                suggestion="Confirm the target is grounded in historical data.",
                extensions={"metric_id": metric_id, "suspicion": suspicion}
            ))

    return findings