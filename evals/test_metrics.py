from prd_reviewer.metrics import check_metrics
from prd_reviewer.schema import ReviewOutput
from evals.scoring import evaluate_review
import json

def run_for_seed(seed_id: str, prd_path: str, answer_key_data: dict):
    with open(prd_path, "r") as f:
        prd_text = f.read()

    print(f"\n{'='*60}")
    print(f"Running metrics pipeline on {seed_id}")
    print(f"{'='*60}")

    findings = check_metrics(prd_text)
    review_output = ReviewOutput(prd_id=seed_id, findings=findings)

    # Support both the new nested schema and the old flat one
    if "seed_02" in answer_key_data and seed_id in answer_key_data:
        key_for_seed = answer_key_data[seed_id]
    elif "seed_02" in answer_key_data and seed_id == "seed_02":
        key_for_seed = answer_key_data["seed_02"]
    else:
        key_for_seed = answer_key_data

    results = evaluate_review(key_for_seed, review_output)

    print(json.dumps(results, indent=2))
    print("\n--- Raw Findings ---")
    for f in findings:
        print(f"[{f.finding_type}] Sev: {f.severity} | Quote: '{f.evidence[0].quote[:80]}'")

# --- MAIN TEST BLOCK ---
if __name__ == "__main__":
    # Use standard json.load instead of the custom load_json
    with open("evals/answer_key.json", "r") as f:
        answer_key_data = json.load(f)

    # Seed_01 is the top-level object
    seed_01_key = {k: v for k, v in answer_key_data.items() if k != "seed_02"}
    run_for_seed("seed_01", "evals/apps/seed_01.md", seed_01_key)

    # Seed_02 is the nested object
    if "seed_02" in answer_key_data:
        run_for_seed("seed_02", "evals/apps/seed_02.md", answer_key_data)