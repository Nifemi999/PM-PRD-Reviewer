from prd_reviewer.clarity import check_clarity
from evals.scoring import load_json, evaluate_review
from prd_reviewer.schema import ReviewOutput
import json

with open("evals/apps/seed_01.md", "r") as f:
    prd_text = f.read()

print("Sending PRD to model for clarity check...")
findings = check_clarity(prd_text)

review_output = ReviewOutput(prd_id="seed_01", findings=findings)
answer_key = load_json("evals/answer_key.json")
results = evaluate_review(answer_key, review_output)

print("\n=== CLARITY PIPELINE TEST ===")
print(json.dumps(results, indent=2))
print("\n--- Raw Findings ---")
for f in findings:
    print(f"[{f.finding_type}] Sev: {f.severity} | Key: {f.severity_key} | Quotes: '{f.evidence[0].quote}' vs '{f.evidence[1].quote if len(f.evidence) > 1 else ''}'")