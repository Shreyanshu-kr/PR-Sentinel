export type SeverityLevel = 'critical' | 'high' | 'medium' | 'low'
export type ConfidenceLevel = 'high' | 'medium' | 'low'
export type FindingCategory = 'bug' | 'security' | 'performance' | 'code_quality'
export type FindingSource = 'gemini' | 'bandit' | 'semgrep'
export type OverallStatus = 'passed' | 'needs_attention'
export type ScannerStatus =
  | 'completed'
  | 'skipped'
  | 'unavailable'
  | 'failed'
  | 'timed_out'
export type StaticAnalysisStatus =
  | 'completed'
  | 'partial'
  | 'skipped'
  | 'unavailable'
  | 'failed'

export interface ReviewRequest {
  source_code: string
  file_path: string
  language?: string | null
}

export interface ReviewFinding {
  title: string
  description: string
  severity: SeverityLevel
  confidence: ConfidenceLevel
  category: FindingCategory
  file_path: string
  line_number: number | null
  evidence: string
  suggestion: string
  source: FindingSource
}

export interface ScannerToolResult {
  name: 'bandit' | 'semgrep'
  status: ScannerStatus
  findings_count: number
  message: string | null
}

export interface StaticAnalysisSummary {
  status: StaticAnalysisStatus
  tools: ScannerToolResult[]
}

export interface ReviewResponse {
  summary: string
  overall_status: OverallStatus
  findings: ReviewFinding[]
  static_analysis: StaticAnalysisSummary | null
}

export type RepositoryReviewStatus = 'passed' | 'needs_attention' | 'partial'

export interface RepositoryReviewRequest {
  url: string
  branch?: string | null
  max_files?: number | null
}

export interface SkippedFile {
  path: string
  reason: string
}

export interface SeverityCounts {
  critical: number
  high: number
  medium: number
  low: number
}

export interface CategoryCounts {
  bug: number
  security: number
  performance: number
  code_quality: number
}

export interface FileReviewGroup {
  file_path: string
  findings_count: number
  findings: ReviewFinding[]
}

export interface RepositoryReviewResponse {
  repository: import('./github').RepositoryInfo
  branch: string
  overall_status: RepositoryReviewStatus
  summary: string
  total_discovered_files: number
  total_analyzed_files: number
  total_findings: number
  severity_counts: SeverityCounts
  category_counts: CategoryCounts
  findings: ReviewFinding[]
  findings_by_file: FileReviewGroup[]
  skipped_files: SkippedFile[]
  warnings: string[]
  static_analysis: StaticAnalysisSummary
}
