import type {
  FileContentResponse,
  HealthResponse,
  RepositoryInfo,
  RepositoryTreeResponse,
} from '../../src/types/github'
import type {
  RepositoryReviewResponse,
  ReviewResponse,
} from '../../src/types/review'

export const mockHealth: HealthResponse = {
  status: 'ok',
  service: 'PR Sentinel API',
  version: '0.5.0',
  environment: 'e2e',
  timestamp: '2026-12-23T00:00:00Z',
}

export const mockFlaskRepo: RepositoryInfo = {
  name: 'flask',
  owner: 'pallets',
  full_name: 'pallets/flask',
  description: 'The Python micro framework for building web applications.',
  stars: 73660,
  forks: 17366,
  language: 'Python',
  default_branch: 'main',
  html_url: 'https://github.com/pallets/flask',
  updated_at: '2026-12-20T00:00:00Z',
  visibility: 'public',
  is_private: false,
}

export const mockSecondRepo: RepositoryInfo = {
  name: 'demo-app',
  owner: 'acme',
  full_name: 'acme/demo-app',
  description: 'Second repository for switching and isolation tests.',
  stars: 42,
  forks: 7,
  language: 'TypeScript',
  default_branch: 'main',
  html_url: 'https://github.com/acme/demo-app',
  updated_at: '2026-12-21T00:00:00Z',
  visibility: 'public',
  is_private: false,
}

export const mockFlaskTree: RepositoryTreeResponse = {
  owner: 'pallets',
  repo: 'flask',
  default_branch: 'main',
  truncated: false,
  limit_reached: false,
  total_items: 5,
  ignored_items: 0,
  items: [
    { path: 'src', name: 'src', type: 'tree', size: null },
    { path: 'src/flask', name: 'flask', type: 'tree', size: null },
    { path: 'src/flask/app.py', name: 'app.py', type: 'blob', size: 120 },
    { path: 'src/flask/helpers.py', name: 'helpers.py', type: 'blob', size: 80 },
    { path: 'README.md', name: 'README.md', type: 'blob', size: 60 },
  ],
}

export const mockSecondTree: RepositoryTreeResponse = {
  owner: 'acme',
  repo: 'demo-app',
  default_branch: 'main',
  truncated: false,
  limit_reached: false,
  total_items: 1,
  ignored_items: 0,
  items: [{ path: 'index.ts', name: 'index.ts', type: 'blob', size: 50 }],
}

export const mockFiles: Record<string, FileContentResponse> = {
  'src/flask/app.py': {
    owner: 'pallets',
    repo: 'flask',
    branch: 'main',
    path: 'src/flask/app.py',
    name: 'app.py',
    size: 120,
    language: 'python',
    encoding: 'utf-8',
    is_binary: false,
    content: [
      'import os',
      '',
      'def run_command(cmd):',
      '    return os.system(cmd)',
      '',
      'def greet():',
      '    print("hello")',
      '',
    ].join('\n'),
    message: null,
  },
  'src/flask/helpers.py': {
    owner: 'pallets',
    repo: 'flask',
    branch: 'main',
    path: 'src/flask/helpers.py',
    name: 'helpers.py',
    size: 80,
    language: 'python',
    encoding: 'utf-8',
    is_binary: false,
    content: 'def add(a: int, b: int) -> int:\n    return a + b\n',
    message: null,
  },
  'README.md': {
    owner: 'pallets',
    repo: 'flask',
    branch: 'main',
    path: 'README.md',
    name: 'README.md',
    size: 60,
    language: 'markdown',
    encoding: 'utf-8',
    is_binary: false,
    content: '# Flask\n\nA Python micro web framework.\n',
    message: null,
  },
  'index.ts': {
    owner: 'acme',
    repo: 'demo-app',
    branch: 'main',
    path: 'index.ts',
    name: 'index.ts',
    size: 50,
    language: 'typescript',
    encoding: 'utf-8',
    is_binary: false,
    content: 'export const version = "1.0.0"\n',
    message: null,
  },
}

export const mockSingleFileReview: ReviewResponse = {
  summary: 'Detected command injection risk and a minor code-quality suggestion.',
  overall_status: 'needs_attention',
  findings: [
    {
      title: 'Bandit B605: start process with a shell',
      description: 'Passing dynamic input to os.system can lead to command injection.',
      severity: 'high',
      confidence: 'high',
      category: 'security',
      file_path: 'src/flask/app.py',
      line_number: 4,
      evidence: 'return os.system(cmd)',
      suggestion: 'Use subprocess.run with a list of arguments and shell=False.',
      source: 'bandit',
    },
    {
      title: 'Debug print statement',
      description: 'Avoid leaving print calls in library code.',
      severity: 'low',
      confidence: 'medium',
      category: 'code_quality',
      file_path: 'src/flask/app.py',
      line_number: 7,
      evidence: 'print("hello")',
      suggestion: 'Use structured logging instead.',
      source: 'gemini',
    },
    {
      title: 'Semgrep: python command injection',
      description: 'Static rule matched os.system call.',
      severity: 'critical',
      confidence: 'low',
      category: 'security',
      file_path: 'src/flask/app.py',
      line_number: 4,
      evidence: 'return os.system(cmd)',
      suggestion: 'Replace os.system with safer subprocess invocation.',
      source: 'semgrep',
    },
  ],
  static_analysis: {
    status: 'completed',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 1, message: null },
      { name: 'semgrep', status: 'completed', findings_count: 1, message: null },
    ],
  },
}

export const mockCleanFileReview: ReviewResponse = {
  summary: 'No issues detected in this helper file.',
  overall_status: 'passed',
  findings: [],
  static_analysis: {
    status: 'completed',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 0, message: null },
      { name: 'semgrep', status: 'completed', findings_count: 0, message: null },
    ],
  },
}

export const mockRepoReviewPartial: RepositoryReviewResponse = {
  repository: mockFlaskRepo,
  branch: 'main',
  overall_status: 'partial',
  summary: 'Analyzed 2 source file(s) in pallets/flask (1 skipped) and found 2 potential issue(s).',
  total_discovered_files: 3,
  total_analyzed_files: 2,
  total_findings: 2,
  severity_counts: { critical: 0, high: 1, medium: 0, low: 1 },
  category_counts: { bug: 0, security: 1, performance: 0, code_quality: 1 },
  findings: [
    mockSingleFileReview.findings[0],
    mockSingleFileReview.findings[1],
  ],
  findings_by_file: [
    {
      file_path: 'src/flask/app.py',
      findings_count: 2,
      findings: [
        mockSingleFileReview.findings[0],
        mockSingleFileReview.findings[1],
      ],
    },
  ],
  skipped_files: [
    { path: '.env', reason: 'Excluded security-sensitive or credential file' },
  ],
  warnings: ['Review failed for src/flask/slow.py: AI provider timed out.'],
  static_analysis: {
    status: 'partial',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 1, message: null },
      { name: 'semgrep', status: 'unavailable', findings_count: 0, message: 'Semgrep not found.' },
    ],
  },
}

export const mockRepoReviewEmpty: RepositoryReviewResponse = {
  repository: mockFlaskRepo,
  branch: 'main',
  overall_status: 'passed',
  summary: 'No eligible source files were analyzed in pallets/flask (1 skipped).',
  total_discovered_files: 1,
  total_analyzed_files: 0,
  total_findings: 0,
  severity_counts: { critical: 0, high: 0, medium: 0, low: 0 },
  category_counts: { bug: 0, security: 0, performance: 0, code_quality: 0 },
  findings: [],
  findings_by_file: [],
  skipped_files: [
    { path: 'README.md', reason: 'Unsupported file extension' },
  ],
  warnings: [],
  static_analysis: { status: 'skipped', tools: [] },
}
