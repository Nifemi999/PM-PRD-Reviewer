from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

Criterion = Literal["metrics", "requirements", "scope", "clarity", "readiness"]
Severity = Literal["high", "medium", "low"]
SeveritySource = Literal["code_fixed", "code_keyed", "code_rubric", "model_provisional"]


class Evidence(BaseModel):
    quote: str
    section: Optional[str] = None
    status: Literal["verified", "partial", "missing_section"] = "verified"


class Finding(BaseModel):
    criterion: Criterion
    finding_type: str
    severity: Severity
    severity_source: SeveritySource
    severity_key: Optional[str] = None
    evidence: List[Evidence]
    issue: str
    suggestion: Optional[str] = None
    extensions: Dict[str, Any] = Field(default_factory=dict)


class ReviewOutput(BaseModel):
    prd_id: str
    findings: List[Finding]
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def summary_counts(self) -> Dict[str, int]:
        counts = {"high": 0, "medium": 0, "low": 0, "total": len(self.findings)}
        for finding in self.findings:
            counts[finding.severity] += 1
        return counts