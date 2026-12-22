from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.github import RepositoryInfo
from app.schemas.review import ReviewFinding, StaticAnalysisSummary

RepositoryReviewStatus = Literal["passed", "needs_attention", "partial"]


class RepositoryReviewRequest(BaseModel):
    url: str = Field(
        ...,
        min_length=1,
        description="HTTPS GitHub repository URL to analyze.",
    )
    branch: Optional[str] = Field(
        default=None,
        max_length=200,
        description="Optional branch name (defaults to repository default branch).",
    )
    max_files: Optional[int] = Field(
        default=None,
        ge=1,
        le=25,
        description="Optional cap on the number of source files to analyze.",
    )


class SkippedFile(BaseModel):
    path: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)


class SeverityCounts(BaseModel):
    critical: int = Field(default=0, ge=0)
    high: int = Field(default=0, ge=0)
    medium: int = Field(default=0, ge=0)
    low: int = Field(default=0, ge=0)


class CategoryCounts(BaseModel):
    bug: int = Field(default=0, ge=0)
    security: int = Field(default=0, ge=0)
    performance: int = Field(default=0, ge=0)
    code_quality: int = Field(default=0, ge=0)


class FileReviewGroup(BaseModel):
    file_path: str = Field(..., min_length=1)
    findings_count: int = Field(default=0, ge=0)
    findings: list[ReviewFinding] = Field(default_factory=list)


class RepositoryReviewResponse(BaseModel):
    repository: RepositoryInfo
    branch: str
    overall_status: RepositoryReviewStatus
    summary: str = Field(..., min_length=1, max_length=2000)
    total_discovered_files: int = Field(default=0, ge=0)
    total_analyzed_files: int = Field(default=0, ge=0)
    total_findings: int = Field(default=0, ge=0)
    severity_counts: SeverityCounts = Field(default_factory=SeverityCounts)
    category_counts: CategoryCounts = Field(default_factory=CategoryCounts)
    findings: list[ReviewFinding] = Field(default_factory=list)
    findings_by_file: list[FileReviewGroup] = Field(default_factory=list)
    skipped_files: list[SkippedFile] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    static_analysis: StaticAnalysisSummary
