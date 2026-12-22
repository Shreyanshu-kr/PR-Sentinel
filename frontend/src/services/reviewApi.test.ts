import { afterEach, describe, expect, it, vi } from 'vitest'
import { isValidReviewResponse, reviewSourceFile } from './reviewApi'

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
      reviewSourceFile({ source_code: 'x = 1', file_path: 'a.py' }),
    ).rejects.toThrow('Received an unexpected response format from the review API.')
  })
})
