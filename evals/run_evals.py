import argparse
import json
from pathlib import Path
from typing import List, Optional

from evals.scoring import evaluate_review, get_prd_answer_key, load_json
from prd_reviewer.reviewer import ALL_CRITERIA, review_prd


def run_eval_suite(
    *,
    seeds: Optional[List[str]] = None,
    criteria: Optional[List[str]] = None,
    answer_key_path: str = "evals/answer_key.json",
) -> dict:
    answer_key_data = load_json(answer_key_path)
    available_prds = list(answer_key_data.get("prds", {}).keys())
    selected_seeds = seeds or available_prds
    selected_criteria = criteria or list(ALL_CRITERIA)

    reports = {}
    total_seeded = 0
    total_detected = 0
    total_findings = 0
    total_false_flags = 0

    for seed_id in selected_seeds:
        prd_key = get_prd_answer_key(answer_key_data, seed_id)
        prd_path = Path(prd_key["prd_path"])
        prd_text = prd_path.read_text(encoding="utf-8")

        # For focused regression seeds like seed_vacuous, only evaluate the criteria present in the key
        # unless the user explicitly passed --criteria
        if criteria is None and seed_id == "seed_vacuous":
            seed_criteria = sorted({f["criterion"] for f in prd_key["seeded_flaws"]})
        else:
            seed_criteria = selected_criteria

        review_output = review_prd(
            prd_text,
            prd_id=seed_id,
            criteria=seed_criteria,
            deduplicate_cross_criterion=False,
        )
        score = evaluate_review(prd_key, review_output, criteria_filter=seed_criteria)
        reports[seed_id] = score

        total_seeded += score["counts"]["seeded_flaws"]
        total_detected += score["counts"]["detected"]
        total_findings += score["counts"]["actual_findings"]
        total_false_flags += score["counts"]["false_flags"]

    overall_recall = (total_detected / total_seeded) * 100 if total_seeded else 100.0
    overall_ffr = (total_false_flags / total_findings) * 100 if total_findings else 0.0

    return {
        "aggregate": {
            "seeds_run": selected_seeds,
            "total_seeded_flaws": total_seeded,
            "total_detected": total_detected,
            "total_findings": total_findings,
            "total_false_flags": total_false_flags,
            "overall_detection_rate": f"{overall_recall:.1f}%",
            "overall_false_flag_rate": f"{overall_ffr:.1f}%",
        },
        "per_seed": reports,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run PM-PRD-Reviewer evaluation suite.")
    parser.add_argument(
        "--seed",
        nargs="+",
        default=None,
        help="Specific seed IDs to evaluate (e.g. seed_01 seed_02). Defaults to all.",
    )
    parser.add_argument(
        "--criteria",
        nargs="+",
        choices=list(ALL_CRITERIA),
        default=None,
        help="Subset of criteria to evaluate.",
    )
    args = parser.parse_args(argv)

    summary = run_eval_suite(seeds=args.seed, criteria=args.criteria)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
