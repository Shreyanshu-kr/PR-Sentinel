import type { Page, Route } from '@playwright/test'
import {
  mockCleanFileReview,
  mockFiles,
  mockFlaskRepo,
  mockFlaskTree,
  mockHealth,
  mockRepoReviewPartial,
  mockSecondRepo,
  mockSecondTree,
  mockSingleFileReview,
} from '../fixtures/mockData'

export async function fulfillJson(route: Route, body: unknown, status = 200) {
  await route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })
}

export async function mockDefaultApi(page: Page) {
  await page.route('**/api/health', (route) => fulfillJson(route, mockHealth))

  await page.route('**/api/auth/me', (route) =>
    fulfillJson(route, {
      user_id: '42',
      username: 'e2e-user',
      avatar_url: 'https://avatars.githubusercontent.com/u/42',
      csrf_token: 'e2e-csrf-token',
    }),
  )

  await page.route('**/api/github/repository*', (route) => {
    const url = new URL(route.request().url()).searchParams.get('url') ?? ''
    if (url.includes('acme/demo-app')) {
      return fulfillJson(route, mockSecondRepo)
    }
    return fulfillJson(route, mockFlaskRepo)
  })

  await page.route('**/api/github/tree*', (route) => {
    const repo = new URL(route.request().url()).searchParams.get('repo') ?? ''
    if (repo === 'demo-app') {
      return fulfillJson(route, mockSecondTree)
    }
    return fulfillJson(route, mockFlaskTree)
  })

  await page.route('**/api/github/file*', (route) => {
    const path = new URL(route.request().url()).searchParams.get('path') ?? ''
    const file = mockFiles[path]
    if (!file) {
      return fulfillJson(route, { detail: `File not found: ${path}` }, 404)
    }
    return fulfillJson(route, file)
  })

  await page.route('**/api/review/file', async (route) => {
    const body = route.request().postDataJSON() as { file_path?: string }
    if (body?.file_path === 'src/flask/helpers.py') {
      return fulfillJson(route, mockCleanFileReview)
    }
    return fulfillJson(route, mockSingleFileReview)
  })

  await page.route('**/api/review/repository', (route) =>
    fulfillJson(route, mockRepoReviewPartial),
  )
}
