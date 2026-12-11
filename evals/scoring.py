import json
from typing import Any, Dict, Iterable, List, Optional, Set

from prd_reviewer.schema import Finding, ReviewOutput


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_prd_answer_key(answer_key_data: dict, prd_id: str) -> dict:
    """Resolve the answer-key block for a specific prd_id (supports v2.0 and legacy schemas)."""
    if "prds" in answer_key_data and prd_id in answer_key_data["prds"]:
        return answer_key_data["prds"][prd_id]
    if prd_id in answer_key_data and isinstance(answer_key_data[prd_id], dict):
        return answer_key_data[prd_id]
    if "seeded_flaws" in answer_key_data:
        return answer_key_data
    raise KeyError(f"PRD '{prd_id}' not found in answer key.")


def _finding_searchable_text(finding: Finding) -> str:
    quotes = " ".join(ev.quote for ev in finding.evidence)
    return f"{quotes} {finding.issue} {finding.severity_key or ''}".lower()


def _keyword_match_score(flaw: dict, finding: Finding) -> int:
    keywords = flaw.get("evidence_keywords") or []
    if not keywords:
        return 1
    haystack = _finding_searchable_text(finding)
    hits = sum(1 for kw in keywords if kw.lower() in haystack)
    return hits


def evaluate_review(
    answer_key: dict,
    reviewer_output: ReviewOutput,
    *,
    criteria_filter: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Score a ReviewOutput against seeded flaws using 1-to-1 matching with evidence
    keyword verification, precision/false-flag rate, severity calibration, and
    per-criterion breakdown."""
    # Allow passing either the top-level answer_key.json or a single PRD entry
    if "prds" in answer_key:
        prd_key = get_prd_answer_key(answer_key, reviewer_output.prd_id)
    else:
        prd_key = answer_key

    active_criteria: Optional[Set[str]] = None
    if criteria_filter is not None:
        active_criteria = set(criteria_filter)
    elif reviewer_output.metadata.get("criteria_run"):
        active_criteria = set(reviewer_output.metadata["criteria_run"])

    seeded_flaws = [
        flaw
        for flaw in prd_key["seeded_flaws"]
        if active_criteria is None or flaw["criterion"] in active_criteria
    ]
    actual_findings = [
        finding
        for finding in reviewer_output.findings
        if active_criteria is None or finding.criterion in active_criteria
    ]

    detected: List[dict] = []
    missed: List[dict] = []
    matched_finding_indices: Set[int] = set()
    severity_matches = 0
    severity_mismatches: List[dict] = []

    # 1. Greedy 1-to-1 matching: pick the highest keyword-overlap unused finding per seeded flaw
    for flaw in seeded_flaws:
        acceptable = [flaw["finding_type"]] + flaw.get("acceptable_alternatives", [])
        requires_keywords = bool(flaw.get("evidence_keywords"))

        best_idx: Optional[int] = None
        best_score = -1
        best_is_primary = False

        for idx, finding in enumerate(actual_findings):
            if idx in matched_finding_indices:
                continue
            if finding.criterion != flaw["criterion"]:
                continue
            if finding.finding_type not in acceptable:
                continue

            kw_score = _keyword_match_score(flaw, finding)
            if requires_keywords and kw_score == 0:
                continue

            is_primary = finding.finding_type == flaw["finding_type"]
            rank = (kw_score * 10) + (1 if is_primary else 0)
            if rank > best_score:
                best_score = rank
                best_idx = idx
                best_is_primary = is_primary

        if best_idx is not None:
            matched_finding_indices.add(best_idx)
            matched_finding = actual_findings[best_idx]
            detected.append(
                {
                    **flaw,
                    "_matched_type": matched_finding.finding_type,
                    "_matched_severity": matched_finding.severity,
                    "_alt": not best_is_primary,
                }
            )
            if matched_finding.severity == flaw["expected_severity"]:
                severity_matches += 1
            else:
                severity_mismatches.append(
                    {
                        "flaw_id": flaw.get("id", flaw["finding_type"]),
                        "expected": flaw["expected_severity"],
                        "actual": matched_finding.severity,
                        "description": flaw["description"],
                    }
                )
        else:
            missed.append(flaw)

    # 2. False flags: actual findings that did not match any seeded flaw
    false_flags = [
        finding
        for idx, finding in enumerate(actual_findings)
        if idx not in matched_finding_indices
    ]

    # 3. Aggregate metrics
    total_flaws = len(seeded_flaws)
    total_findings = len(actual_findings)
    detection_rate = (len(detected) / total_flaws) * 100 if total_flaws > 0 else 100.0
    false_flag_rate = (len(false_flags) / total_findings) * 100 if total_findings > 0 else 0.0
    precision_rate = ((total_findings - len(false_flags)) / total_findings) * 100 if total_findings > 0 else 100.0
    calibration_rate = (severity_matches / len(detected)) * 100 if detected else 0.0

    # 4. Per-criterion breakdown
    per_criterion: Dict[str, Dict[str, Any]] = {}
    detected_keys = {(d.get("id"), d.get("description")) for d in detected}

    for flaw in seeded_flaws:
        crit = flaw["criterion"]
        stats = per_criterion.setdefault(
            crit, {"detected": 0, "total": 0, "false_flags": 0, "rate": "0.0%"}
        )
        stats["total"] += 1
        if (flaw.get("id"), flaw.get("description")) in detected_keys:
            stats["detected"] += 1

    for ff in false_flags:
        stats = per_criterion.setdefault(
            ff.criterion, {"detected": 0, "total": 0, "false_flags": 0, "rate": "N/A"}
        )
        stats["false_flags"] += 1

    for stats in per_criterion.values():
        if stats["total"] > 0:
            stats["rate"] = f"{(stats['detected'] / stats['total']) * 100:.1f}%"

    return {
        "prd_id": reviewer_output.prd_id,
        "criteria_evaluated": sorted(active_criteria) if active_criteria else "all",
        "counts": {
            "seeded_flaws": total_flaws,
            "actual_findings": total_findings,
            "detected": len(detected),
            "missed": len(missed),
            "false_flags": len(false_flags),
        },
        "metrics": {
            "detection_rate": f"{detection_rate:.1f}%",
            "precision": f"{precision_rate:.1f}%",
            "false_flag_rate": f"{false_flag_rate:.1f}%",
            "severity_calibration": f"{calibration_rate:.1f}%",
        },
        "per_criterion": per_criterion,
        "details": {
            "detected": [
                f"{f.get('id', '')} [{f['criterion']}/{f['_matched_type']}] {f['description']}"
                for f in detected
            ],
            "missed": [
                f"{f.get('id', '')} [{f['criterion']}/{f['finding_type']}] {f['description']}"
                for f in missed
            ],
            "severity_mismatches": severity_mismatches,
            "false_flags": [f"[{f.criterion}/{f.finding_type}] {f.issue}" for f in false_flags],
        },
    }