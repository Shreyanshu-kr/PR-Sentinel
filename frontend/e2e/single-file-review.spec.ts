import { expect, test } from '@playwright/test'
import { fulfillJson, mockDefaultApi } from './helpers/apiMocks'
import { mockSingleFileReview } from './fixtures/mockData'

async function openFlaskAppPy(page: import('@playwright/test').Page) {
  await page.goto('/')
  await page
    .getByLabel('GitHub repository URL')
    .fill('https://github.com/pallets/flask')
  await page.getByRole('button', { name: /analyze repository/i }).click()
  await page.getByRole('button', { name: 'src', exact: true }).click()
  await page.getByRole('button', { name: 'flask', exact: true }).click()
  await page.getByRole('button', { name: 'app.py', exact: true }).click()
  await expect(page.getByText('return os.system(cmd)')).toBeVisible()
}

test.describe('Single-file AI review', () => {
  test('reviews file on click, renders findings, filters, and highlights target line', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    let capturedPayload: Record<string, unknown> | null = null

    await page.route('**/api/review/file', async (route) => {
      capturedPayload = route.request().postDataJSON() as Record<string, unknown>
      await fulfillJson(route, mockSingleFileReview)
    })

    await openFlaskAppPy(page)

    // Must not auto-review on file selection
    expect(capturedPayload).toBeNull()

    await page.getByRole('button', { name: 'Review This File' }).click()

    const results = page.getByRole('region', { name: 'AI Code Review Results' })
    await expect(
      results.getByText(
        'Detected command injection risk and a minor code-quality suggestion.',
      ),
    ).toBeVisible()
    expect(capturedPayload).toMatchObject({
      file_path: 'src/flask/app.py',
      language: 'python',
    })

    // Scanner status panel
    await expect(results.getByText('Static Analysis Status')).toBeVisible()
    await expect(results.getByText('Overall: completed')).toBeVisible()

    // Expand finding and check evidence + suggestion
    await results
      .getByRole('button', { name: /expand finding: bandit b605/i })
      .click()
    await expect(
      results.getByText(
        'Use subprocess.run with a list of arguments and shell=False.',
      ),
    ).toBeVisible()

    // Filter by severity
    await results.getByLabel('Filter by severity').selectOption('low')
    await expect(results.getByText('Debug print statement')).toBeVisible()
    await expect(
      results.getByText('Bandit B605: start process with a shell'),
    ).toBeHidden()

    // Filter by source
    await results.getByLabel('Filter by severity').selectOption('all')
    await results.getByLabel('Filter by source').selectOption('semgrep')
    await expect(
      results.getByText('Semgrep: python command injection'),
    ).toBeVisible()
    await expect(results.getByText('Debug print statement')).toBeHidden()

    // Filter by category (empty match) & reset
    await results.getByLabel('Filter by source').selectOption('all')
    await results.getByLabel('Filter by category').selectOption('performance')
    await expect(
      results.getByText('No findings match your current filters'),
    ).toBeVisible()
    await results.getByRole('button', { name: /reset/i }).first().click()

    // Filter by confidence
    await results.getByLabel('Filter by confidence').selectOption('high')
    await expect(
      results.getByText('Bandit B605: start process with a shell'),
    ).toBeVisible()
    await expect(results.getByText('Debug print statement')).toBeHidden()

    // Clicking line link highlights line 4 in CodeViewer
    await results.getByRole('button', { name: 'line 4' }).first().click()
    await expect(page.locator('[data-line-number="4"]')).toHaveClass(/bg-amber-500\/15/)
  })

  test('clears previous findings and ignores stale review response when switching files', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    let releaseSlowReview!: () => void
    const slowGate = new Promise<void>((resolve) => {
      releaseSlowReview = resolve
    })

    await page.route('**/api/review/file', async (route) => {
      const body = route.request().postDataJSON() as { file_path?: string }
      if (body.file_path === 'src/flask/app.py') {
        await slowGate
        await fulfillJson(route, mockSingleFileReview)
        return
      }
      await fulfillJson(route, {
        summary: 'No issues detected in helpers.py.',
        overall_status: 'passed',
        findings: [],
        static_analysis: { status: 'completed', tools: [] },
      })
    })

    await openFlaskAppPy(page)
    await page.getByRole('button', { name: 'Review This File' }).click()
    await expect(
      page.getByText(/running ai & static analysis review/i),
    ).toBeVisible()

    // Switch to helpers.py while app.py review is still pending
    await page.getByRole('button', { name: 'helpers.py', exact: true }).click()
    await expect(page.getByText('def add(a: int, b: int) -> int:')).toBeVisible()

    // Resolve stale app.py review — must NOT appear under helpers.py
    releaseSlowReview()
    await expect(
      page.getByText('Bandit B605: start process with a shell'),
    ).toBeHidden()
    await expect(
      page.getByText(
        'Detected command injection risk and a minor code-quality suggestion.',
      ),
    ).toBeHidden()
  })
})
