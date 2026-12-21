from typing import Literal, Optional

from pydantic import BaseModel, Field

SeverityLevel = Literal["critical", "high", "medium", "low"]
ConfidenceLevel = Literal["high", "medium", "low"]
FindingCategory = Literal["bug", "security", "performance", "code_quality"]
FindingSource = Literal["gemini", "bandit", "semgrep"]
OverallStatus = Literal["passed", "needs_attention"]
ScannerStatus = Literal["completed", "skipped", "unavailable", "failed", "timed_out"]
StaticAnalysisStatus = Literal["completed", "partial", "skipped", "unavailable", "failed"]


class FileReviewRequest(BaseModel):
    source_code: str = Field(
        ...,
        description="Source code content to review (treated as untrusted data).",
    )
    file_path: str = Field(
        ...,
        description="Path or filename of the submitted source file.",
    )
    language: Optional[str] = Field(
        default=None,
        max_length=50,
        description="Optional programming language hint (e.g. python, typescript).",
    )


class ReviewFinding(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=2000)
    severity: SeverityLevel
    confidence: ConfidenceLevel
    category: FindingCategory
    file_path: str = Field(..., min_length=1, max_length=500)
    line_number: Optional[int] = Field(default=None, ge=1)
    evidence: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Short exact excerpt from the submitted source code supporting this finding.",
    )
    suggestion: str = Field(..., min_length=1, max_length=2000)
    source: FindingSource = Field(
        default="gemini",
        description="Origin tool that produced this finding.",
    )


class ScannerToolResult(BaseModel):
    name: Literal["bandit", "semgrep"]
    status: ScannerStatus
    findings_count: int = Field(default=0, ge=0)
    message: Optional[str] = Field(default=None, max_length=500)


class StaticAnalysisSummary(BaseModel):
    status: StaticAnalysisStatus
    tools: list[ScannerToolResult] = Field(default_factory=list)


class FileReviewResponse(BaseModel):
    summary: str = Field(..., min_length=1, max_length=2000)
    overall_status: OverallStatus
    findings: list[ReviewFinding] = Field(default_factory=list)
    static_analysis: Optional[StaticAnalysisSummary] = None
