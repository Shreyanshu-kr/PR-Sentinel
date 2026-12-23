import { expect, test } from '@playwright/test'
import { fulfillJson, mockDefaultApi } from './helpers/apiMocks'
import { mockRepoReviewEmpty, mockRepoReviewPartial } from './fixtures/mockData'

test.describe('Full repository review', () => {
  test('renders summary, metrics, warnings, skipped files, grouped findings, and jumps to line', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    let capturedRepoBody: Record<string, unknown> | null = null

    await page.route('**/api/review/repository', async (route) => {
      capturedRepoBody = route.request().postDataJSON() as Record<string, unknown>
      await fulfillJson(route, mockRepoReviewPartial)
    })

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()

    const repoBtn = page.getByRole('button', {
      name: /review entire repository/i,
    })
    await expect(repoBtn).toBeVisible()
    expect(capturedRepoBody).toBeNull()

    await repoBtn.click()

    const report = page.getByRole('region', { name: 'Repository Review Report' })
    await expect(report.getByText('Partial', { exact: true })).toBeVisible()
    expect(capturedRepoBody).toEqual({
      url: 'https://github.com/pallets/flask',
      branch: 'main',
    })

    await expect(
      report.getByText('Review failed for src/flask/slow.py: AI provider timed out.'),
    ).toBeVisible()

    // Expand skipped files panel
    await report.getByRole('button', { name: /skipped files/i }).click()
    await expect(report.getByText('.env')).toBeVisible()
    await expect(
      report.getByText('Excluded security-sensitive or credential file'),
    ).toBeVisible()

    // Filter grouped findings
    await report.getByLabel('Filter by source').selectOption('gemini')
    await expect(report.getByText('Debug print statement')).toBeVisible()
    await expect(
      report.getByText('Bandit B605: start process with a shell'),
    ).toBeHidden()

    // Reset and jump from finding to file line
    await report.getByRole('button', { name: /reset/i }).click()
    await report.getByRole('button', { name: 'line 4' }).first().click()
    await expect(page.getByText('return os.system(cmd)')).toBeVisible()
    await expect(page.locator('[data-line-number="4"]')).toHaveClass(/bg-amber-500\/15/)
  })

  test('shows honest empty message when zero eligible files were analyzed', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    await page.route('**/api/review/repository', (route) =>
      fulfillJson(route, mockRepoReviewEmpty),
    )

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()
    await page.getByRole('button', { name: /review entire repository/i }).click()

    await expect(
      page.getByText('No eligible source files were analyzed', { exact: true }),
    ).toBeVisible()
  })

  test('clears previous repository review when switching repositories', async ({
    page,
  }) => {
    await mockDefaultApi(page)
    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()
    await page.getByRole('button', { name: /review entire repository/i }).click()
    await expect(
      page.getByRole('region', { name: 'Repository Review Report' }),
    ).toBeVisible()

    // Load a second repository
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/acme/demo-app')
    await page.getByRole('button', { name: /analyze repository/i }).click()
    await expect(
      page.getByText('Second repository for switching and isolation tests.'),
    ).toBeVisible()
    await expect(
      page.getByRole('region', { name: 'Repository Review Report' }),
    ).toBeHidden()
  })
})
