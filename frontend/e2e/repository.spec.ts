import { expect, test } from '@playwright/test'
import { fulfillJson, mockDefaultApi } from './helpers/apiMocks'
import { mockFlaskRepo } from './fixtures/mockData'

test.describe('GitHub repository exploration', () => {
  test('loads metadata, expands folders, and displays source file content', async ({
    page,
  }) => {
    await mockDefaultApi(page)

    let releaseRepo!: () => void
    const repoGate = new Promise<void>((resolve) => {
      releaseRepo = resolve
    })
    await page.route('**/api/github/repository*', async (route) => {
      await repoGate
      await fulfillJson(route, mockFlaskRepo)
    })

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('https://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()

    await expect(page.getByRole('button', { name: /analyzing/i })).toBeDisabled()
    releaseRepo()

    await expect(
      page.getByText('The Python micro framework for building web applications.'),
    ).toBeVisible()
    await expect(page.getByText('73,660')).toBeVisible()
    await expect(page.getByText('17,366')).toBeVisible()

    // Navigate folders: src -> flask -> app.py
    await page.getByRole('button', { name: 'src', exact: true }).click()
    await page.getByRole('button', { name: 'flask', exact: true }).click()
    await page.getByRole('button', { name: 'app.py', exact: true }).click()

    await expect(page.getByText('src/flask/app.py')).toBeVisible()
    await expect(page.getByText('return os.system(cmd)')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Copy' })).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Review This File' }),
    ).toBeEnabled()
  })

  test('validates invalid URLs before calling the backend', async ({ page }) => {
    let repoRequests = 0
    await mockDefaultApi(page)
    await page.route('**/api/github/repository*', (route) => {
      repoRequests += 1
      return fulfillJson(route, mockFlaskRepo)
    })

    await page.goto('/')
    await page
      .getByLabel('GitHub repository URL')
      .fill('http://github.com/pallets/flask')
    await page.getByRole('button', { name: /analyze repository/i }).click()

    await expect(page.getByRole('alert')).toContainText(
      /only https urls are supported/i,
    )
    expect(repoRequests).toBe(0)
  })
})
