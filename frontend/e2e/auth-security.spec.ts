import { expect, test } from '@playwright/test'
import { fulfillJson, mockDefaultApi } from './helpers/apiMocks'

async function openFlaskReadme(page: import('@playwright/test').Page) {
  await page.goto('/')
  await page
    .getByLabel('GitHub repository URL')
    .fill('https://github.com/pallets/flask')
  await page.getByRole('button', { name: /analyze repository/i }).click()
  await page.getByRole('button', { name: 'README.md', exact: true }).click()
}

test.describe('Authentication and security flows', () => {
  test('shows sign-in control when unauthenticated', async ({ page }) => {
    await mockDefaultApi(page)
    await page.route('**/api/auth/me', (route) =>
      fulfillJson(route, { detail: 'Authentication required.' }, 401),
    )

    await openFlaskReadme(page)
    await expect(
      page.getByRole('button', { name: /sign in with github/i }),
    ).toBeVisible()
  })

  test('sends X-CSRF-Token on file review and logout requests', async ({ page }) => {
    await mockDefaultApi(page)
    let capturedReviewCsrf: string | undefined
    let capturedLogoutCsrf: string | undefined

    await page.route('**/api/review/file', async (route) => {
      capturedReviewCsrf = route.request().headers()['x-csrf-token']
      await fulfillJson(route, {
        summary: 'Clean file.',
        overall_status: 'passed',
        findings: [],
        static_analysis: { status: 'completed', tools: [] },
      })
    })
    await page.route('**/api/auth/logout', async (route) => {
      capturedLogoutCsrf = route.request().headers()['x-csrf-token']
      await fulfillJson(route, { status: 'logged_out' })
    })

    await openFlaskReadme(page)
    await expect(page.getByText('e2e-user')).toBeVisible()

    await page.getByRole('button', { name: 'Review This File' }).click()
    await expect(
      page.getByRole('region', { name: 'AI Code Review Results' }),
    ).toBeVisible()
    expect(capturedReviewCsrf).toBe('e2e-csrf-token')

    await page.getByRole('button', { name: /sign out/i }).click()
    await expect(
      page.getByRole('button', { name: /sign in with github/i }),
    ).toBeVisible()
    expect(capturedLogoutCsrf).toBe('e2e-csrf-token')
  })

  test('clears session and shows sign-in on 401 from review API', async ({ page }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/file', (route) =>
      fulfillJson(route, { detail: 'Authentication required.' }, 401),
    )

    await openFlaskReadme(page)
    await page.getByRole('button', { name: 'Review This File' }).click()

    await expect(page.getByRole('alert')).toContainText(/session expired/i)
    await expect(
      page.getByRole('button', { name: /sign in with github/i }),
    ).toBeVisible()
  })

  test('displays accessible 429 rate-limit feedback with Retry-After countdown', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/file', (route) =>
      route.fulfill({
        status: 429,
        contentType: 'application/json',
        headers: {
          'Retry-After': '30',
          'X-Error-Code': 'rate_limit_exceeded',
        },
        body: JSON.stringify({ detail: 'Rate limit exceeded.' }),
      }),
    )

    await openFlaskReadme(page)
    await page.getByRole('button', { name: 'Review This File' }).click()
    await expect(page.getByRole('alert')).toContainText(/too many requests/i)
    await expect(page.getByText(/try again in 00:\d{2}/i)).toBeVisible()
  })

  test('displays accessible 429 daily quota feedback', async ({ page }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/file', (route) =>
      route.fulfill({
        status: 429,
        contentType: 'application/json',
        headers: {
          'Retry-After': '3600',
          'X-Error-Code': 'daily_quota_exceeded',
        },
        body: JSON.stringify({ detail: 'Daily review quota exceeded.' }),
      }),
    )

    await openFlaskReadme(page)
    await page.getByRole('button', { name: 'Review This File' }).click()
    await expect(page.getByRole('alert')).toContainText(
      /daily review allowance reached/i,
    )
  })

  test('displays safe error on 403 CSRF rejection', async ({ page }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/file', (route) =>
      fulfillJson(route, { detail: 'Invalid CSRF token.' }, 403),
    )

    await openFlaskReadme(page)
    await page.getByRole('button', { name: 'Review This File' }).click()
    await expect(page.getByRole('alert')).toContainText(
      /security verification failed/i,
    )
  })
})
