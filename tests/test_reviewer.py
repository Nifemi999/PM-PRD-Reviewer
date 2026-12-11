import json
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from evals.scoring import evaluate_review, get_prd_answer_key, load_json
from prd_reviewer.clarity import check_clarity
from prd_reviewer.llm import extract_json_payload
from prd_reviewer.metrics import check_metrics
from prd_reviewer.parser import extract_section, parse_prd, verify_quote
from prd_reviewer.readiness import check_readiness
from prd_reviewer.requirements import check_requirements
from prd_reviewer.reviewer import format_markdown_report, review_prd
from prd_reviewer.schema import Evidence, Finding, ReviewOutput
from prd_reviewer.scope import check_scope

ROOT = Path(__file__).resolve().parent.parent
SEED_01_PATH = ROOT / "evals" / "apps" / "seed_01.md"
SEED_02_PATH = ROOT / "evals" / "apps" / "seed_02.md"
SEED_VACUOUS_PATH = ROOT / "evals" / "apps" / "seed_vacuous.md"
ANSWER_KEY_PATH = ROOT / "evals" / "answer_key.json"


class StubLLMClient:
    """Deterministic stub client routing responses based on prompt signature."""

    def __init__(self, handler: Callable[[str, str, Optional[str]], Any]) -> None:
        self._handler = handler
        self.calls: List[Dict[str, Any]] = []

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Any:
        self.calls.append(
            {"system_prompt": system_prompt, "user_prompt": user_prompt, "model": model}
        )
        return self._handler(system_prompt, user_prompt, model)


class TestParserAndUtilities(unittest.TestCase):
    def test_parse_14_section_seed_01_preserves_subsections(self):
        text = SEED_01_PATH.read_text(encoding="utf-8")
        parsed = parse_prd(text)

        self.assertEqual(parsed.section_count if hasattr(parsed, "section_count") else len(parsed.raw_sections), 14)
        expected_slots = {
            "overview",
            "problem",
            "goals",
            "metrics",
            "users",
            "scope",
            "non_goals",
            "requirements",
            "non_functional",
            "ux",
            "technical",
            "risks",
            "release",
            "open_questions",
        }
        self.assertEqual(set(parsed.sections.keys()), expected_slots)

        # Ensure ### subsections inside Requirements are NOT truncated!
        req_body = parsed.get("requirements")
        self.assertIn("### 8.1 Thread Creation & Viewing", req_body)
        self.assertIn("### 8.2 Mentions & Notifications", req_body)
        self.assertIn("Mobile push alerts for mentions", req_body)

    def test_parse_14_section_seed_02(self):
        text = SEED_02_PATH.read_text(encoding="utf-8")
        parsed = parse_prd(text)
        self.assertEqual(len(parsed.raw_sections), 14)
        self.assertIn("One-Click Express Checkout", parsed.title)
        self.assertIn("Apple Pay", parsed.get("non_goals"))
        self.assertIn("UK and EU shoppers", parsed.get("release"))

    def test_extract_section_handles_numbered_headings(self):
        text = SEED_01_PATH.read_text(encoding="utf-8")
        metrics_body = extract_section(text, ["Success Metrics"])
        self.assertIn("Thread Adoption Rate", metrics_body)

    def test_verify_quote_exact_and_fabrication(self):
        text = SEED_01_PATH.read_text(encoding="utf-8")
        ok, status = verify_quote(
            "Native iOS and Android mobile apps are out of scope for v1", text
        )
        self.assertTrue(ok)
        self.assertEqual(status, "verified")

        bad_ok, bad_status = verify_quote(
            "This sentence was completely hallucinated by the model and never existed", text
        )
        self.assertFalse(bad_ok)
        self.assertEqual(bad_status, "unverified")

    def test_extract_json_payload_handles_fences_and_prose(self):
        fenced = 'Sure! Here is the JSON:\n```json\n[{"a": 1}]\n```'
        self.assertEqual(extract_json_payload(fenced), [{"a": 1}])
        bare = 'Result: {"ok": true} done.'
        self.assertEqual(extract_json_payload(bare), {"ok": True})


class TestPipelinesDeterministic(unittest.TestCase):
    def test_missing_sections_emit_code_fixed_findings_without_llm(self):
        # Stub that fails if invoked — missing sections shouldn't even call the LLM
        def should_not_call(*_args):
            raise AssertionError("LLM should not be called when required sections are missing")

        stub = StubLLMClient(should_not_call)
        minimal_prd = "# Empty PRD\n\n## 1. Overview\nJust a placeholder."

        metrics_f = check_metrics(minimal_prd, llm_client=stub)
        self.assertEqual([f.finding_type for f in metrics_f], ["missing_section"])

        req_f = check_requirements(minimal_prd, llm_client=stub)
        self.assertEqual([f.finding_type for f in req_f], ["missing_section"])

        scope_f = check_scope(minimal_prd, llm_client=stub)
        self.assertEqual(
            {f.finding_type for f in scope_f}, {"missing_scope", "missing_non_goals"}
        )

        clarity_f = check_clarity(minimal_prd, llm_client=stub)
        self.assertEqual(clarity_f, [])

    def test_clarity_rejects_fabricated_quotes_and_maps_section_pair_severity(self):
        text = SEED_01_PATH.read_text(encoding="utf-8")

        def handler(_sys, _user, _model):
            return [
                {
                    "section_a": "Non-Goals",
                    "section_b": "Requirements",
                    "quote_a": "Native iOS and Android mobile apps are out of scope for v1",
                    "quote_b": "Send push notifications to iOS and Android devices when a user is @mentioned in a thread",
                    "issue": "Non-goals excludes native iOS/Android while requirements mandates mobile push alerts.",
                },
                {
                    "section_a": "Scope",
                    "section_b": "Goals",
                    "quote_a": "Totally fabricated quote not in PRD",
                    "quote_b": "Another fake quote",
                    "issue": "Hallucination should be dropped.",
                },
            ]

        findings = check_clarity(text, llm_client=StubLLMClient(handler))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].severity, "high")
        self.assertEqual(findings[0].severity_source, "code_rubric")
        self.assertEqual(findings[0].severity_key, "non_goals ↔ requirements")

    def test_metrics_pipeline_guardrail_incomplete_suspicious_and_scope_conflict(self):
        text = SEED_01_PATH.read_text(encoding="utf-8")

        def handler(_sys, user_prompt, _model):
            # Verify Scope & Non-Goals context was passed to metrics pipeline
            self.assertIn("Native iOS and Android mobile apps are out of scope", user_prompt)
            return [
                {
                    "metric_name": "Thread Adoption Rate",
                    "quote": "Increase weekly active channel replies from 28% to 40% of DAU within 60 days of GA.",
                    "has_baseline": True,
                    "has_target": True,
                    "has_timeframe": True,
                    "is_guardrail": False,
                    "is_plausible": True,
                    "plausibility_reason": "",
                    "conflicts_with_scope": False,
                    "scope_conflict_quote": "",
                    "scope_conflict_reason": "",
                },
                {
                    "metric_name": "Collaboration Satisfaction",
                    "quote": "Improve team collaboration satisfaction score by 20%.",
                    "has_baseline": False,
                    "has_target": True,
                    "has_timeframe": False,
                    "is_guardrail": False,
                    "is_plausible": True,
                    "plausibility_reason": "",
                    "conflicts_with_scope": False,
                    "scope_conflict_quote": "",
                    "scope_conflict_reason": "",
                },
                {
                    "metric_name": "Mobile Mention Engagement",
                    "quote": "Achieve 35% mobile push notification open rate on iOS and Android within 30 days of launch.",
                    "has_baseline": True,
                    "has_target": True,
                    "has_timeframe": True,
                    "is_guardrail": False,
                    "is_plausible": True,
                    "plausibility_reason": "",
                    "conflicts_with_scope": True,
                    "scope_conflict_quote": "Native iOS and Android mobile apps are out of scope for v1",
                    "scope_conflict_reason": "Tracks iOS and Android push opens despite mobile apps being out of scope.",
                },
            ]

        findings = check_metrics(text, llm_client=StubLLMClient(handler))
        types = {f.finding_type for f in findings}
        self.assertEqual(
            types, {"incomplete_metric", "scope_metric_mismatch", "missing_guardrail"}
        )

    def test_end_to_end_seed_01_and_seed_02_against_answer_key(self):
        answer_key = load_json(str(ANSWER_KEY_PATH))
        seed_01_text = SEED_01_PATH.read_text(encoding="utf-8")
        seed_02_text = SEED_02_PATH.read_text(encoding="utf-8")

        def seed_01_handler(_sys, user_prompt, _model):
            if "Scope & Non-Goals" not in user_prompt and "## Non-Goals" in user_prompt:
                return {
                    "unbounded_scope_items": [
                        {
                            "quote": "General channel UX improvements and other messaging enhancements as needed across all client surfaces.",
                            "reason": "Open-ended catch-all across all client surfaces.",
                        }
                    ],
                    "vacuous_non_goals": [
                        {
                            "quote": "We will not build a buggy experience or degrade message security.",
                            "reason": "Tautological non-goal that excludes no real feature.",
                        }
                    ],
                }
            if "auditing a PRD's Goals and Success Metrics" in user_prompt:
                return [
                    {
                        "metric_name": "Thread Adoption Rate",
                        "quote": "Increase weekly active channel replies from 28% to 40% of DAU within 60 days of GA.",
                        "has_baseline": True,
                        "has_target": True,
                        "has_timeframe": True,
                        "is_guardrail": False,
                        "is_plausible": True,
                        "conflicts_with_scope": False,
                    },
                    {
                        "metric_name": "Collaboration Satisfaction",
                        "quote": "Improve team collaboration satisfaction score by 20%.",
                        "has_baseline": False,
                        "has_target": True,
                        "has_timeframe": False,
                        "is_guardrail": False,
                        "is_plausible": True,
                        "conflicts_with_scope": False,
                    },
                    {
                        "metric_name": "Mobile Mention Engagement",
                        "quote": "Achieve 35% mobile push notification open rate on iOS and Android within 30 days of launch.",
                        "has_baseline": True,
                        "has_target": True,
                        "has_timeframe": True,
                        "is_guardrail": False,
                        "is_plausible": True,
                        "conflicts_with_scope": True,
                        "scope_conflict_quote": "Native iOS and Android mobile apps are out of scope for v1",
                        "scope_conflict_reason": "Measures iOS/Android push opens even though mobile is excluded.",
                    },
                ]
            if "Senior QA Engineer" in user_prompt:
                return [
                    {
                        "text": "Display an inline thread reply counter and participant avatar stack beneath each parent message.",
                        "priority": "P1",
                        "grade": "missing_ac",
                        "reason": "No acceptance criterion attached.",
                        "out_of_scope": False,
                    },
                    {
                        "text": "Autocomplete @mention dropdown as the user types a display name or handle inside a thread composer. Autocomplete results should appear quickly as the user types.",
                        "priority": "P1",
                        "grade": "weak",
                        "reason": "'Quickly' has no measurable latency threshold.",
                        "out_of_scope": False,
                    },
                    {
                        "text": "Highlight unread mentions in the Threads inbox. The Threads inbox should feel clean, intuitive, and delightful to scan.",
                        "priority": "P2",
                        "grade": "untestable",
                        "reason": "Subjective and unobservable criteria.",
                        "out_of_scope": False,
                    },
                    {
                        "text": "Allow users to mute individual threads so they stop receiving mention alerts for that thread.",
                        "priority": "none",
                        "grade": "testable",
                        "reason": "Testable AC but missing priority.",
                        "out_of_scope": False,
                    },
                    {
                        "text": "Send push notifications to iOS and Android devices when a user is @mentioned in a thread.",
                        "priority": "P1",
                        "grade": "testable",
                        "reason": "Testable AC, but conflicts with Non-Goals.",
                        "out_of_scope": True,
                        "scope_conflict_quote": "Native iOS and Android mobile apps are out of scope for v1",
                        "scope_conflict_reason": "Requires iOS/Android push alerts despite mobile being out of scope.",
                    },
                ]
            if "cross-section consistency audit" in user_prompt:
                return [
                    {
                        "section_a": "non_goals",
                        "section_b": "requirements",
                        "quote_a": "Native iOS and Android mobile apps are out of scope for v1",
                        "quote_b": "Send push notifications to iOS and Android devices when a user is @mentioned in a thread.",
                        "issue": "Non-goals excludes native iOS/Android while requirements mandates mobile push alerts.",
                    },
                    {
                        "section_a": "metrics",
                        "section_b": "non_goals",
                        "quote_a": "Achieve 35% mobile push notification open rate on iOS and Android within 30 days of launch.",
                        "quote_b": "Native iOS and Android mobile apps are out of scope for v1",
                        "issue": "Metrics measures iOS/Android push open rate despite mobile being out of scope.",
                    },
                ]
            if "execution-readiness sections" in user_prompt:
                return [
                    {
                        "finding_type": "weak_problem_evidence",
                        "section": "problem",
                        "quote": "Teams frequently complain that busy channels are hard to follow and important messages get lost in the scrollback.",
                        "issue": "Anecdotal problem claim with no quantitative metrics or research counts.",
                    },
                    {
                        "finding_type": "vague_persona",
                        "section": "users",
                        "quote": "All PulseChat users and anyone who communicates at work and wants better messaging.",
                        "issue": "Generic catch-all user definition.",
                    },
                    {
                        "finding_type": "unacknowledged_dependency",
                        "section": "technical",
                        "quote": "Thread mention routing relies on the Notifications Platform team's upcoming v2 event bus migration and the Search Indexing service schema update so threaded messages remain searchable.",
                        "issue": "External dependencies lack owner, delivery date, SLA, or fallback.",
                    },
                    {
                        "finding_type": "missing_risk_mitigation",
                        "section": "risks",
                        "quote": "High-volume threads on channels with 10,000+ members could trigger lock contention on thread_subscriptions and degrade Postgres primary performance.",
                        "issue": "Database write amplification risk has no mitigation plan or owner.",
                    },
                    {
                        "finding_type": "missing_launch_criteria",
                        "section": "release",
                        "quote": "Phase 3 (Week 3 — July 15): General Availability (100% rollout) to all Web and Desktop workspaces.",
                        "issue": "Rollout phases have no go/no-go gates or rollback triggers.",
                    },
                ]
            raise AssertionError(f"Unexpected prompt: {user_prompt[:120]}")

        review_1 = review_prd(seed_01_text, prd_id="seed_01", llm_client=StubLLMClient(seed_01_handler))
        score_1 = evaluate_review(answer_key, review_1)

        self.assertEqual(score_1["metrics"]["detection_rate"], "100.0%")
        self.assertEqual(score_1["metrics"]["false_flag_rate"], "0.0%")
        self.assertEqual(score_1["metrics"]["severity_calibration"], "100.0%")
        self.assertEqual(score_1["counts"]["seeded_flaws"], 17)

        report_md = format_markdown_report(review_1)
        self.assertIn("# PRD Review:", report_md)
        self.assertIn("## Metrics", report_md)
        self.assertIn("## Readiness", report_md)

        # Also validate answer_key schema & scoring on seed_02 with 1-to-1 matching check
        seed_02_key = get_prd_answer_key(answer_key, "seed_02")
        self.assertEqual(len(seed_02_key["seeded_flaws"]), 7)
        self.assertTrue(SEED_02_PATH.is_file())
        self.assertTrue(SEED_VACUOUS_PATH.is_file())

    def test_scoring_enforces_one_to_one_matching_and_keyword_precision(self):
        answer_key = load_json(str(ANSWER_KEY_PATH))
        # Return only ONE contradiction for seed_02 (Apple Pay) — must NOT satisfy both contradictions!
        output = ReviewOutput(
            prd_id="seed_02",
            findings=[
                Finding(
                    criterion="clarity",
                    finding_type="contradiction",
                    severity="high",
                    severity_source="code_rubric",
                    severity_key="non_goals ↔ requirements",
                    evidence=[
                        Evidence(quote="Apple Pay, Google Pay, and Buy-Now-Pay-Later providers (Klarna, Affirm) are out of scope for v1."),
                        Evidence(quote="Support Apple Pay biometric confirmation inside the Express Checkout sheet"),
                    ],
                    issue="Apple Pay is out of scope yet required.",
                )
            ],
            metadata={"criteria_run": ["clarity"]},
        )
        score = evaluate_review(answer_key, output)
        self.assertEqual(score["counts"]["seeded_flaws"], 2)
        self.assertEqual(score["counts"]["detected"], 1)
        self.assertEqual(score["counts"]["missed"], 1)
        self.assertEqual(score["counts"]["false_flags"], 0)


if __name__ == "__main__":
    unittest.main()
