from typing import Any, List, Optional

from prd_reviewer.llm import LLMClient, get_default_client, get_fast_model
from prd_reviewer.parser import ParsedPRD, parse_prd, verify_quote
from prd_reviewer.schema import Evidence, Finding


def _validate_metric_item(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("quote"), str) or not item["quote"].strip():
        return False
    for bool_field in ("has_baseline", "has_target", "has_timeframe", "is_guardrail", "is_plausible"):
        if not isinstance(item.get(bool_field), bool):
            return False
    return True


def check_metrics(
    prd_text: str,
    *,
    parsed: Optional[ParsedPRD] = None,
    llm_client: Optional[LLMClient] = None,
    model: Optional[str] = None,
) -> List[Finding]:
    """Audit Goals & Success Metrics for completeness, plausibility, guardrails,
    and alignment with the PRD's Scope / Non-Goals boundaries."""
    doc = parsed or parse_prd(prd_text)
    findings: List[Finding] = []

    goals_text = doc.get("goals")
    metrics_text = doc.get("metrics")

    if not goals_text and not metrics_text:
        findings.append(
            Finding(
                criterion="metrics",
                finding_type="missing_section",
                severity="high",
                severity_source="code_fixed",
                evidence=[
                    Evidence(
                        quote="No Goals or Success Metrics section found",
                        section="metrics",
                        status="missing_section",
                    )
                ],
                issue="The PRD does not have a Goals or Success Metrics section.",
                suggestion="Add a Success Metrics section with baselines, targets, timeframes, and guardrail metrics.",
            )
        )
        return findings

    # Prefer dedicated Success Metrics section when present; include Goals as context so
    # qualitative objectives aren't confused with KPIs unless there is no Metrics section.
    if metrics_text:
        target_section_label = "metrics"
        metrics_block = f"## Success Metrics\n{metrics_text}"
        if goals_text:
            metrics_block = f"## Goals (Context)\n{goals_text}\n\n{metrics_block}"
    else:
        target_section_label = "goals"
        metrics_block = f"## Goals\n{goals_text}"

    scope_context = doc.scope_context()
    scope_prompt_block = (
        f"\n\nScope & Non-Goals Context (use ONLY to check if any metric measures something out of scope):\n{scope_context}"
        if scope_context
        else ""
    )

    prompt = f"""You are a Staff Product Manager auditing a PRD's Goals and Success Metrics.

{metrics_block}{scope_prompt_block}

Extract EVERY distinct metric or measurable goal claim from the primary metrics section (or Goals section if no dedicated Success Metrics section exists). Do NOT extract purely qualitative vision bullets if a dedicated Success Metrics section already holds the KPIs.

Return ONLY a JSON array where each element has these exact fields:
- "metric_name": short name of the metric (e.g., "Thread Adoption Rate")
- "quote": verbatim quote from the PRD describing this metric
- "has_baseline": boolean — true ONLY if a current/starting value is stated (e.g., "from 40%", "baseline: 120ms")
- "has_target": boolean — true ONLY if a specific numeric target is stated (e.g., "to 55%", "< 200ms", "+15%")
- "has_timeframe": boolean — true ONLY if a concrete timeframe/deadline is stated (e.g., "by Q3", "within 60 days of GA")
- "is_guardrail": boolean — true if this metric is a guardrail / counter-metric (e.g., crash rate, p99 latency, churn, support tickets, error rate, unsubscribe rate)
- "is_plausible": boolean — false ONLY if the numeric target is clearly unrealistic or mathematically implausible (e.g., "NPS of 100", "10x engagement in 2 weeks", "0ms latency", "100% conversion")
- "plausibility_reason": short explanation if is_plausible is false, otherwise ""
- "conflicts_with_scope": boolean — true ONLY if this metric explicitly measures a platform, channel, user segment, or feature that is explicitly EXCLUDED in Non-Goals or outside Scope
- "scope_conflict_quote": verbatim quote from Scope or Non-Goals that contradicts this metric (empty string "" if conflicts_with_scope is false)
- "scope_conflict_reason": one-sentence explanation if conflicts_with_scope is true, otherwise ""

Return ONLY the JSON array. No prose, no markdown fences."""

    client = llm_client or get_default_client()
    chosen_model = model or get_fast_model()

    try:
        parsed_items = client.complete_json(
            system_prompt="You are a Staff Product Manager. Return only a valid JSON array.",
            user_prompt=prompt,
            model=chosen_model,
            temperature=0.0,
        )
    except Exception as e:
        print(f"Warning: Metrics model call failed: {e}")
        return findings

    if not isinstance(parsed_items, list):
        print("Warning: Metrics model did not return a list.")
        return findings

    valid_metrics_count = 0
    has_any_guardrail = False

    for idx, item in enumerate(parsed_items):
        if not _validate_metric_item(item):
            print(f"Warning: Discarding malformed metric item: {item}")
            continue

        quote = item["quote"].strip()
        is_valid_quote, quote_status = verify_quote(quote, doc.raw_text)
        if not is_valid_quote:
            print(f"Warning: Discarding metric finding with unverified quote: {quote}")
            continue

        valid_metrics_count += 1
        metric_id = f"M{idx + 1}"
        metric_name = str(item.get("metric_name") or metric_id).strip()

        if item["is_guardrail"]:
            has_any_guardrail = True

        # 1. Incomplete metric (missing baseline, target, or timeframe)
        missing_fields: List[str] = []
        if not item["has_baseline"]:
            missing_fields.append("baseline")
        if not item["has_target"]:
            missing_fields.append("target")
        if not item["has_timeframe"]:
            missing_fields.append("timeframe")

        # Guardrails often specify an ongoing threshold (e.g. "< 0.1% error rate") without a deadline;
        # require target on guardrails, and require baseline+target+timeframe on primary metrics.
        if item["is_guardrail"]:
            missing_for_check = [f for f in missing_fields if f == "target"]
        else:
            missing_for_check = missing_fields

        if missing_for_check:
            missing_str = ", ".join(missing_for_check)
            findings.append(
                Finding(
                    criterion="metrics",
                    finding_type="incomplete_metric",
                    severity="high",
                    severity_source="code_keyed",
                    severity_key=f"missing:{'+'.join(missing_for_check)}",
                    evidence=[Evidence(quote=quote, section=target_section_label, status=quote_status)],
                    issue=f"Metric '{metric_name}' is incomplete: missing {missing_str}.",
                    suggestion=f"Add a concrete {missing_str} so success can be measured objectively.",
                    extensions={
                        "metric_id": metric_id,
                        "metric_name": metric_name,
                        "missing_fields": missing_for_check,
                    },
                )
            )

        # 2. Suspicious / implausible metric target
        if not item["is_plausible"]:
            reason = str(item.get("plausibility_reason") or "Target appears unrealistic for the stated timeframe.").strip()
            findings.append(
                Finding(
                    criterion="metrics",
                    finding_type="suspicious_metric_value",
                    severity="medium",
                    severity_source="code_rubric",
                    severity_key="implausible_target",
                    evidence=[Evidence(quote=quote, section=target_section_label, status=quote_status)],
                    issue=f"Metric '{metric_name}' has an implausible target: {reason}",
                    suggestion="Calibrate the target against historical data or comparable feature launches.",
                    extensions={"metric_id": metric_id, "metric_name": metric_name},
                )
            )

        # 3. Cross-criterion check: metric measures something excluded by Scope / Non-Goals
        if item.get("conflicts_with_scope") is True and scope_context:
            scope_quote = str(item.get("scope_conflict_quote") or "").strip()
            scope_ok, scope_status = verify_quote(scope_quote, scope_context)
            if scope_ok:
                conflict_reason = str(
                    item.get("scope_conflict_reason")
                    or "Metric tracks an area excluded by Scope or Non-Goals."
                ).strip()
                findings.append(
                    Finding(
                        criterion="metrics",
                        finding_type="scope_metric_mismatch",
                        severity="high",
                        severity_source="code_rubric",
                        severity_key="metrics ↔ scope",
                        evidence=[
                            Evidence(quote=quote, section=target_section_label, status=quote_status),
                            Evidence(quote=scope_quote, section="scope", status=scope_status),
                        ],
                        issue=f"Metric '{metric_name}' conflicts with Scope/Non-Goals: {conflict_reason}",
                        suggestion="Align the metric with in-scope capabilities or update Scope/Non-Goals.",
                        extensions={"metric_id": metric_id, "metric_name": metric_name},
                    )
                )

    # 4. Missing guardrail metric when primary metrics exist (applicable to dedicated metrics sections)
    if metrics_text and valid_metrics_count > 0 and not has_any_guardrail:
        first_line = next((ln.strip() for ln in metrics_text.splitlines() if ln.strip()), metrics_text[:120])
        _, line_status = verify_quote(first_line, doc.raw_text)
        findings.append(
            Finding(
                criterion="metrics",
                finding_type="missing_guardrail",
                severity="medium",
                severity_source="code_fixed",
                severity_key="no_guardrail_metric",
                evidence=[
                    Evidence(
                        quote=first_line,
                        section="metrics",
                        status="verified" if line_status == "verified" else "partial",
                    )
                ],
                issue="Success Metrics defines primary KPIs but no guardrail (counter-)metrics to protect quality, reliability, or user health.",
                suggestion="Add at least one guardrail metric (e.g., error rate, p95 latency, crash-free sessions, or churn/support ticket volume).",
            )
        )

    return findings