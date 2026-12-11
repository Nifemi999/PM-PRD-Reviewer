# PM-PRD-Reviewer

An automated Product Requirements Document (PRD) reviewer for Product Managers, built around a **hybrid architecture**: LLMs handle structured extraction and cross-section reasoning, while deterministic Python rubrics enforce quote verification and severity calibration.

## Architecture

Every PRD is parsed once via `prd_reviewer.parser.parse_prd` into canonical slots covering the standard 14-section PRD outline (preserving nested `###` subsections and numbered headings). A shared **Scope & Non-Goals boundary context** is passed into downstream pipelines so cross-criterion drift (e.g., metrics or requirements violating Non-Goals) is caught directly.

### Review Criteria (`prd_reviewer/`)

| Criterion | Module | What It Checks | Severity Assignment |
| --- | --- | --- | --- |
| **Scope** | `prd_reviewer/scope.py` | Missing `Scope`/`Non-Goals`, open-ended/unbounded scope statements, vacuous non-goals | `code_fixed` / `code_rubric` |
| **Metrics** | `prd_reviewer/metrics.py` | Missing section, incomplete metrics (missing baseline/target/timeframe), implausible targets, missing guardrails, scope-metric misalignment | `code_fixed` / `code_keyed` / `code_rubric` |
| **Requirements** | `prd_reviewer/requirements.py` | Functional + NFR checks for missing priority, missing AC, weak/untestable AC, out-of-scope requirements | `code_fixed` / `Priority × Grade` matrix (`code_keyed`) / `code_rubric` |
| **Clarity** | `prd_reviewer/clarity.py` | Multi-section factual contradictions with paired verbatim quote verification | Section-Pair Matrix (`code_rubric` / `model_provisional`) |
| **Readiness** | `prd_reviewer/readiness.py` | Weak problem evidence, vague personas, unacknowledged technical dependencies, risks without mitigations, missing launch/rollback criteria | `code_fixed` / `code_rubric` |

### Key Safeguards
- **Quote Verification**: Model-extracted quotes are normalized and verified against the source PRD (`verify_quote`). Fabricated findings are automatically discarded.
- **Code-Owned Severity**: Models classify facts/grades; Python matrices and rubrics assign severity so calibration stays deterministic.
- **Lazy LLM Initialization**: Importing the package never requires an API key upfront, and all pipelines accept an injectable `llm_client` for deterministic offline unit testing.

## Setup

```bash
pip install -r requirements.txt
```

Set your Groq API key (or any OpenAI-compatible provider):

```bash
export GROQ_API_KEY="your-key-here"
# Optional overrides:
# export PRD_REVIEWER_BASE_URL="https://api.groq.com/openai/v1"
# export PRD_REVIEWER_MODEL="openai/gpt-oss-20b"
# export PRD_REVIEWER_REASONING_MODEL="openai/gpt-oss-120b"
```

## Usage

### Review any Markdown PRD from the CLI

```bash
# Markdown report across all 5 criteria
python -m prd_reviewer evals/apps/seed_01.md

# JSON output for selected criteria
python -m prd_reviewer path/to/your_prd.md --criteria scope metrics clarity --format json
```

### Run the Offline Unit Test Suite (No API Key Needed)

```bash
python3 -m unittest discover -s tests -v
```

### Run Live LLM Evaluations Against the 14-Section Seed PRDs

```bash
# Full evaluation suite across seed_01, seed_02, and seed_vacuous
python -m evals.run_evals

# Evaluate a specific seed or subset of criteria
python -m evals.run_evals --seed seed_01 seed_02 --criteria metrics requirements scope clarity readiness
```

## Seed PRDs (`evals/apps/`)
- **`seed_01.md` (PulseChat — Threaded Replies & `@mentions`)**: Full 14-section B2B SaaS PRD with 17 planted flaws spanning all 5 criteria, including cross-section scope/mobile contradictions.
- **`seed_02.md` (ShopFlow — One-Click Express Checkout)**: Full 14-section B2C e-commerce PRD combining intentionally strong sections (Problem, Personas, Scope, Non-Goals, Guardrails, Technical, Risks) with 7 targeted flaws to measure both recall and false-flag restraint.
- **`seed_vacuous.md`**: Focused regression fixture for vacuous non-goals.
