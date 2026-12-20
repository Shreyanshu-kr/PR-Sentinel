from typing import Literal, Optional

from pydantic import BaseModel, Field

SeverityLevel = Literal["critical", "high", "medium", "low"]
FindingCategory = Literal["bug", "security", "performance", "code_quality"]
OverallStatus = Literal["passed", "needs_attention"]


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
    category: FindingCategory
    file_path: str = Field(..., min_length=1, max_length=500)
    line_number: Optional[int] = Field(default=None, ge=1)
    suggestion: str = Field(..., min_length=1, max_length=2000)


class FileReviewResponse(BaseModel):
    summary: str = Field(..., min_length=1, max_length=2000)
    overall_status: OverallStatus
    findings: list[ReviewFinding] = Field(default_factory=list)
