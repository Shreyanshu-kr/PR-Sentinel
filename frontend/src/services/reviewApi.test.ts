import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from './githubApi'
import {
  isValidReviewResponse,
  reviewRepository,
  reviewSourceFile,
} from './reviewApi'

const validFinding = {
  title: 'Potential command injection',
  description: 'User input may reach shell execution.',
  severity: 'high',
  confidence: 'high',
  category: 'security',
  file_path: 'app.py',
  line_number: 2,
  evidence: 'os.system(cmd)',
  suggestion: 'Use subprocess.run with shell=False.',
  source: 'bandit',
}

const validResponse = {
  summary: 'Found one potential security issue.',
  overall_status: 'needs_attention',
  findings: [validFinding],
  static_analysis: {
    status: 'completed',
    tools: [
      { name: 'bandit', status: 'completed', findings_count: 1, message: null },
      { name: 'semgrep', status: 'skipped', findings_count: 0, message: 'Skipped.' },
    ],
  },
}

afterEach(() => {
  vi.restoreAllMocks()
  window.localStorage.clear()
  window.sessionStorage.clear()
})

describe('isValidReviewResponse', () => {
  it('accepts a complete valid response and nullable optional fields', () => {
    expect(isValidReviewResponse(validResponse)).toBe(true)
    expect(
      isValidReviewResponse({
        summary: 'No issues found.',
        overall_status: 'passed',
        findings: [],
        static_analysis: null,
      }),
    ).toBe(true)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, line_number: null }],
      }),
    ).toBe(true)
  })

  it('rejects missing top-level fields or wrong overall_status', () => {
    expect(isValidReviewResponse(null)).toBe(false)
    expect(isValidReviewResponse({})).toBe(false)
    expect(
      isValidReviewResponse({ ...validResponse, overall_status: 'unknown' }),
    ).toBe(false)
    expect(isValidReviewResponse({ ...validResponse, summary: '' })).toBe(false)
    expect(
      isValidReviewResponse({ ...validResponse, findings: 'not-an-array' }),
    ).toBe(false)
  })

  it('rejects malformed nested findings and invalid enum values', () => {
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, severity: 'extreme' }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, confidence: 'certain' }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, category: 'style' }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, source: 'eslint' }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, line_number: 0 }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, line_number: 2.5 }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, evidence: '' }],
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        findings: [{ ...validFinding, suggestion: undefined }],
      }),
    ).toBe(false)
  })

  it('rejects malformed static_analysis and scanner tool entries', () => {
    expect(
      isValidReviewResponse({
        ...validResponse,
        static_analysis: { status: 'invalid', tools: [] },
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        static_analysis: {
          status: 'partial',
          tools: [
            { name: 'bandit', status: 'broken', findings_count: 0, message: null },
          ],
        },
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        static_analysis: {
          status: 'completed',
          tools: [
            { name: 'pylint', status: 'completed', findings_count: 0, message: null },
          ],
        },
      }),
    ).toBe(false)
    expect(
      isValidReviewResponse({
        ...validResponse,
        static_analysis: {
          status: 'completed',
          tools: [
            { name: 'bandit', status: 'completed', findings_count: -1, message: null },
          ],
        },
      }),
    ).toBe(false)
  })

  it('throws a friendly ApiError (502) when reviewSourceFile receives malformed payload', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          summary: 'ok',
          overall_status: 'needs_attention',
          findings: [{ title: 'incomplete' }],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )

    await expect(
      reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }, 'csrf-test-token'),
    ).rejects.toThrow('Received an unexpected response format from the review API.')
  })

  it('sends credentials and X-CSRF-Token on file and repository reviews without storing tokens', async () => {
    const validRepoReview = {
      repository: { full_name: 'acme/demo' },
      branch: 'main',
      overall_status: 'passed',
      summary: 'Clean repo.',
      total_discovered_files: 1,
      total_analyzed_files: 1,
      total_findings: 0,
      severity_counts: { critical: 0, high: 0, medium: 0, low: 0 },
      category_counts: { bug: 0, security: 0, performance: 0, code_quality: 0 },
      findings: [],
      findings_by_file: [],
      skipped_files: [],
      warnings: [],
      static_analysis: { status: 'skipped', tools: [] },
    }
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input)
      if (url.includes('/api/review/repository')) {
        return Promise.resolve(
          new Response(JSON.stringify(validRepoReview), {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }
      return Promise.resolve(
        new Response(JSON.stringify(validResponse), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    })

    await reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }, 'csrf-abc')
    await reviewRepository({ url: 'https://github.com/acme/demo' }, 'csrf-xyz')

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/review/file',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-CSRF-Token': 'csrf-abc' }),
      }),
    )
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/review/repository',
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
        headers: expect.objectContaining({ 'X-CSRF-Token': 'csrf-xyz' }),
      }),
    )
    expect(window.localStorage.length).toBe(0)
    expect(window.sessionStorage.length).toBe(0)
  })

  it('refuses to call protected endpoints when CSRF token is missing or blank', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    await expect(
      reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }, ''),
    ).rejects.toMatchObject({ status: 401, code: 'missing_csrf_token' })
    await expect(
      reviewRepository({ url: 'https://github.com/acme/demo' }, '   '),
    ).rejects.toMatchObject({ status: 401, code: 'missing_csrf_token' })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it.each([
    ['0', undefined],
    ['-5', undefined],
    ['1.5', undefined],
    ['abc', undefined],
    ['120', 120],
  ])('parses Retry-After header %s safely', async (rawHeader, expectedSeconds) => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Rate limit exceeded.' }), {
        status: 429,
        headers: {
          'Content-Type': 'application/json',
          'Retry-After': rawHeader,
          'X-Error-Code': 'rate_limit_exceeded',
        },
      }),
    )
    try {
      await reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }, 'csrf-ok')
      expect.unreachable('Expected 429 error')
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError)
      const apiErr = err as ApiError
      expect(apiErr.status).toBe(429)
      expect(apiErr.code).toBe('rate_limit_exceeded')
      expect(apiErr.retryAfterSeconds).toBe(expectedSeconds)
    }
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('maps 401, 403, 429 (Retry-After + X-Error-Code), and 503 without retrying POST', async () => {
    const cases: Array<{
      status: number
      headers?: Record<string, string>
      body?: Record<string, unknown>
      expectedCode?: string
      expectedRetryAfter?: number
      expectedText: RegExp
    }> = [
      {
        status: 401,
        body: { detail: 'Authentication required.' },
        expectedText: /session has expired/i,
      },
      {
        status: 403,
        body: { detail: 'Invalid CSRF token.' },
        expectedText: /security verification failed/i,
      },
      {
        status: 429,
        headers: { 'Retry-After': '45', 'X-Error-Code': 'daily_quota_exceeded' },
        body: { detail: 'Daily review quota exceeded.' },
        expectedCode: 'daily_quota_exceeded',
        expectedRetryAfter: 45,
        expectedText: /45s/i,
      },
      {
        status: 429,
        headers: { 'Retry-After': '3600', 'X-Error-Code': 'gemini_daily_budget_exceeded' },
        expectedCode: 'gemini_daily_budget_exceeded',
        expectedRetryAfter: 3600,
        expectedText: /global daily ai review budget/i,
      },
      {
        status: 503,
        body: { detail: 'Service temporarily unavailable.' },
        expectedText: /temporarily unavailable/i,
      },
    ]

    for (const c of cases) {
      const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
        new Response(c.body ? JSON.stringify(c.body) : '', {
          status: c.status,
          headers: { 'Content-Type': 'application/json', ...(c.headers ?? {}) },
        }),
      )
      try {
        await reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }, 'csrf-ok')
        expect.unreachable(`Expected HTTP ${c.status} to throw`)
      } catch (err) {
        expect(err).toBeInstanceOf(ApiError)
        const apiErr = err as ApiError
        expect(apiErr.status).toBe(c.status)
        expect(apiErr.code).toBe(c.expectedCode)
        expect(apiErr.retryAfterSeconds).toBe(c.expectedRetryAfter)
        expect(apiErr.message).toMatch(c.expectedText)
      }
      // Never automatically retry POST review requests
      expect(fetchMock).toHaveBeenCalledTimes(1)
      fetchMock.mockRestore()
    }
  })
})
