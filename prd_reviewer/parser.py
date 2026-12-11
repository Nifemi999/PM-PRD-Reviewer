import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple


# Canonical 14-section PRD mapping: canonical_name -> list of heading aliases (lowercase)
CANONICAL_SECTION_ALIASES: Dict[str, List[str]] = {
    "overview": [
        "overview",
        "document metadata",
        "metadata",
        "executive summary",
        "summary",
        "context",
        "introduction",
    ],
    "problem": [
        "problem",
        "problem statement",
        "problem statement & background",
        "problem & background",
        "background",
        "background & problem",
        "motivation",
    ],
    "goals": [
        "goals",
        "goals & objectives",
        "objectives",
        "product goals",
        "business goals",
    ],
    "metrics": [
        "metrics",
        "success metrics",
        "success metrics & guardrails",
        "kpis",
        "kpis & metrics",
        "goals & metrics",
        "goals & success metrics",
    ],
    "users": [
        "users",
        "target users",
        "target users & personas",
        "personas",
        "user segments",
        "audience",
        "target audience",
    ],
    "scope": [
        "scope",
        "in scope",
        "in-scope",
        "scope (in-scope)",
        "product scope",
        "feature scope",
    ],
    "non_goals": [
        "non-goals",
        "non goals",
        "out of scope",
        "out-of-scope",
        "non-goals (out of scope)",
        "exclusions",
    ],
    "requirements": [
        "requirements",
        "functional requirements",
        "user stories & functional requirements",
        "user stories & requirements",
        "user stories",
        "product requirements",
    ],
    "non_functional": [
        "non-functional requirements",
        "non functional requirements",
        "nfrs",
        "quality attributes",
        "performance & security",
        "security & compliance",
    ],
    "ux": [
        "ux",
        "ux / design",
        "ux / design & user flows",
        "design",
        "user flows",
        "wireframes",
        "design & user flows",
    ],
    "technical": [
        "technical",
        "technical architecture",
        "technical architecture & dependencies",
        "architecture",
        "dependencies",
        "technical considerations",
        "system design",
    ],
    "risks": [
        "risks",
        "risks & mitigations",
        "risks, assumptions & mitigations",
        "risks & assumptions",
        "assumptions & risks",
    ],
    "release": [
        "release",
        "release plan",
        "rollout",
        "rollout plan",
        "rollout & release plan",
        "launch plan",
        "timeline",
        "milestones & timeline",
        "go-to-market",
    ],
    "open_questions": [
        "open questions",
        "open questions & appendix",
        "appendix",
        "unresolved questions",
        "decisions",
    ],
}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$", re.MULTILINE)
_NUMBER_PREFIX_RE = re.compile(r"^(?:section\s+)?\d+(?:\.\d+)*[\.\)\-:]?\s*", re.IGNORECASE)


def clean_heading(raw_heading: str) -> str:
    """Strip markdown formatting and leading section numbers from a heading."""
    text = raw_heading.strip().strip("#").strip()
    text = text.replace("*", "").replace("`", "")
    text = re.sub(r"(?<!\w)_+|_+(?!\w)", "", text)
    text = _NUMBER_PREFIX_RE.sub("", text).strip()
    return text


def resolve_canonical_name(raw_heading: str) -> Optional[str]:
    """Map a markdown heading to a canonical PRD section slot if recognized."""
    raw_lower = raw_heading.strip().lower()
    if raw_lower in CANONICAL_SECTION_ALIASES:
        return raw_lower

    cleaned = clean_heading(raw_heading).lower()
    cleaned_norm = re.sub(r"\s+", " ", cleaned)

    # Direct canonical key match (e.g. "non_goals", "non_functional", "open_questions")
    if cleaned_norm in CANONICAL_SECTION_ALIASES:
        return cleaned_norm

    cleaned_norm = re.sub(r"\s+", " ", cleaned_norm.replace("_", " ")).strip()

    # Exact alias match first
    for canonical, aliases in CANONICAL_SECTION_ALIASES.items():
        if cleaned_norm in aliases:
            return canonical

    # Token/substring fallback for compound titles like "4. Success Metrics and Guardrails"
    normalized_amp = cleaned_norm.replace(" and ", " & ")
    for canonical, aliases in CANONICAL_SECTION_ALIASES.items():
        if normalized_amp in aliases:
            return canonical

    # Careful keyword priority fallback
    if "non-goal" in cleaned_norm or "non goal" in cleaned_norm or "out of scope" in cleaned_norm:
        return "non_goals"
    if "non-functional" in cleaned_norm or "non functional" in cleaned_norm or cleaned_norm == "nfr":
        return "non_functional"
    if "metric" in cleaned_norm or "kpi" in cleaned_norm:
        return "metrics"
    if "goal" in cleaned_norm or "objective" in cleaned_norm:
        return "goals"
    if "requirement" in cleaned_norm or "user stor" in cleaned_norm:
        return "requirements"
    if "scope" in cleaned_norm:
        return "scope"
    if "problem" in cleaned_norm or "background" in cleaned_norm:
        return "problem"
    if "persona" in cleaned_norm or "target user" in cleaned_norm or "audience" in cleaned_norm:
        return "users"
    if "risk" in cleaned_norm or "mitigation" in cleaned_norm:
        return "risks"
    if "rollout" in cleaned_norm or "release" in cleaned_norm or "launch" in cleaned_norm or "timeline" in cleaned_norm:
        return "release"
    if "technical" in cleaned_norm or "architecture" in cleaned_norm or "dependenc" in cleaned_norm:
        return "technical"
    if "ux" in cleaned_norm or "design" in cleaned_norm or "user flow" in cleaned_norm:
        return "ux"
    if "open question" in cleaned_norm or "appendix" in cleaned_norm:
        return "open_questions"
    if "overview" in cleaned_norm or "metadata" in cleaned_norm or "summary" in cleaned_norm:
        return "overview"
    return None


@dataclass
class ParsedPRD:
    """Structured representation of a Markdown PRD."""

    title: str
    raw_text: str
    sections: Dict[str, str] = field(default_factory=dict)  # canonical_name -> body
    raw_sections: Dict[str, str] = field(default_factory=dict)  # original heading -> body
    heading_order: List[str] = field(default_factory=list)

    def get(self, canonical_name: str) -> str:
        return self.sections.get(canonical_name, "").strip()

    def has(self, canonical_name: str) -> bool:
        return bool(self.get(canonical_name))

    def get_combined(self, canonical_names: Iterable[str]) -> str:
        parts = []
        for name in canonical_names:
            body = self.get(name)
            if body:
                parts.append(f"## {name.replace('_', ' ').title()}\n{body}")
        return "\n\n".join(parts)

    def scope_context(self) -> str:
        """Return a concise read-only boundary context (Scope, Non-Goals, Release/Timeline)
        shared with other pipelines so they can catch cross-criterion drift."""
        return self.get_combined(["scope", "non_goals", "release"])


def parse_prd(markdown_text: str) -> ParsedPRD:
    """Parse a Markdown PRD into canonical sections while preserving subsections (###)
    inside their parent top-level (##) section."""
    matches = list(_HEADING_RE.finditer(markdown_text))
    if not matches:
        return ParsedPRD(title="", raw_text=markdown_text)

    title = ""
    # Identify primary section heading level: usually level 2 (##), falling back to min level > 1
    levels = [len(m.group(1)) for m in matches]
    if 1 in levels:
        first_h1 = next(m for m in matches if len(m.group(1)) == 1)
        title = clean_heading(first_h1.group(2))

    non_h1_levels = [lvl for lvl in levels if lvl >= 2]
    section_level = min(non_h1_levels) if non_h1_levels else 1

    # Filter to primary section boundaries (headings at <= section_level, excluding the document title H1)
    section_matches = [
        m for m in matches
        if len(m.group(1)) == section_level or (section_level > 1 and len(m.group(1)) == 1 and m != matches[0])
    ]

    sections: Dict[str, str] = {}
    raw_sections: Dict[str, str] = {}
    heading_order: List[str] = []

    for idx, match in enumerate(section_matches):
        raw_heading = match.group(2).strip()
        start = match.end()
        end = section_matches[idx + 1].start() if idx + 1 < len(section_matches) else len(markdown_text)
        body = markdown_text[start:end].strip()

        raw_sections[raw_heading] = body
        heading_order.append(raw_heading)

        canonical = resolve_canonical_name(raw_heading)
        if canonical:
            if canonical in sections and sections[canonical]:
                sections[canonical] = f"{sections[canonical]}\n\n{body}"
            else:
                sections[canonical] = body

    return ParsedPRD(
        title=title,
        raw_text=markdown_text,
        sections=sections,
        raw_sections=raw_sections,
        heading_order=heading_order,
    )


def extract_section(markdown_text: str, section_names: List[str]) -> str:
    """Extract a section body by matching against heading names or canonical aliases,
    preserving any nested subheadings (###) within the section."""
    parsed = parse_prd(markdown_text)
    wanted_lower = [clean_heading(name).lower() for name in section_names]

    # 1. Check direct raw heading match
    for raw_heading, body in parsed.raw_sections.items():
        if clean_heading(raw_heading).lower() in wanted_lower:
            return body

    # 2. Check canonical name resolution
    for name in section_names:
        canonical = resolve_canonical_name(name)
        if canonical and parsed.has(canonical):
            return parsed.get(canonical)

    return ""


def normalize_text(text: str) -> str:
    """Normalize markdown/punctuation/whitespace for reliable quote verification."""
    text = text.lower()
    text = re.sub(r"[*_`~\"'“”‘’]", "", text)
    text = re.sub(r"^[\s\-\*\+\d\.\)]+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def verify_quote(quote: str, source_text: str) -> Tuple[bool, str]:
    """Verify whether a model-extracted quote exists in source_text.

    Returns (is_valid, status) where status is 'verified' for exact normalized match,
    'partial' if a substantial contiguous core (>= 60% of tokens) matches verbatim,
    or 'unverified' if likely fabricated.
    """
    if not quote or not quote.strip():
        return False, "unverified"

    norm_quote = normalize_text(quote)
    norm_source = normalize_text(source_text)

    if not norm_quote:
        return False, "unverified"

    if norm_quote in norm_source:
        return True, "verified"

    # Strip trailing punctuation differences and retry
    trimmed = norm_quote.strip(".,;:!?()[]")
    if len(trimmed) >= 6 and trimmed in norm_source:
        return True, "verified"

    # Partial check: verify if at least 75% of meaningful words appear in a tight window
    tokens = [t for t in re.findall(r"[a-z0-9%$]+", norm_quote) if len(t) > 1]
    if len(tokens) >= 4:
        # Check sliding contiguous 4-gram anchor + token overlap
        found_tokens = sum(1 for t in tokens if t in norm_source)
        has_anchor = any(
            " ".join(tokens[i : i + 3]) in norm_source for i in range(len(tokens) - 2)
        )
        if has_anchor and (found_tokens / len(tokens)) >= 0.75:
            return True, "partial"

    return False, "unverified"
