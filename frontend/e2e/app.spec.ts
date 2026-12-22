import { expect, test } from '@playwright/test'
import { mockDefaultApi } from './helpers/apiMocks'

test.describe('Application startup', () => {
  test('renders header, online status, and getting-started state without runtime errors', async ({
    page,
  }) => {
    const pageErrors: Error[] = []
    page.on('pageerror', (err) => pageErrors.push(err))

    await mockDefaultApi(page)
    await page.goto('/')

    await expect(page.getByRole('heading', { name: 'PR Sentinel' })).toBeVisible()
    await expect(page.getByText('API Online')).toBeVisible()
    await expect(
      page.getByRole('region', { name: 'Getting Started' }),
    ).toBeVisible()
    await expect(page.getByText('1. Load a Repository')).toBeVisible()
    await expect(page.getByText('2. Inspect or Review Files')).toBeVisible()
    await expect(page.getByText('3. Review the Repository')).toBeVisible()

    expect(pageErrors).toEqual([])
  })
})
