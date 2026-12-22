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
