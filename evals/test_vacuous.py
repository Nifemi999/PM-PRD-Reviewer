import json
from evals.run_evals import run_eval_suite

if __name__ == "__main__":
    results = run_eval_suite(seeds=["seed_vacuous"], criteria=["scope"])
    print("=== VACUOUS NON-GOALS REGRESSION EVAL ===")
    print(json.dumps(results, indent=2))