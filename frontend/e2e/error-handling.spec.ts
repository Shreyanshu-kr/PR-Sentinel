import { expect, test } from '@playwright/test'
import { fulfillJson, mockDefaultApi } from './helpers/apiMocks'

test.describe('Error handling', () => {
  test('shows API Offline when backend health check fails', async ({ page }) => {
    await page.route('**/api/health', (route) => route.abort('failed'))
    await page.goto('/')
    await expect(page.getByText('API Offline')).toBeVisible()
  })

  test('displays GitHub repository rate-limit error', async ({ page }) => {
    await mockDefaultApi(page)
    await page.route('**/api/github/repository*', (route) =>
      fulfillJson(
        route,
        { detail: 'GitHub API rate limit exceeded. Please try again later.' },
        429,
      ),
    )

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()

    await expect(page.getByRole('alert')).toContainText(
      'GitHub API rate limit exceeded',
    )
  })

  test('rejects malformed review API response with friendly error', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/file', (route) =>
      fulfillJson(route, {
        summary: 'ok',
        overall_status: 'needs_attention',
        findings: [{ title: 'incomplete finding' }],
      }),
    )

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()
    await page.getByRole('button', { name: 'README.md', exact: true }).click()
    await page.getByRole('button', { name: 'Review This File' }).click()

    await expect(page.getByRole('alert')).toContainText(
      'Received an unexpected response format from the review API.',
    )
  })
})
