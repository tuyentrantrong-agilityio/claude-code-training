import { expect, test } from '@playwright/test';

// Main flows against the real API and worker with the fake providers (seeded demo data).
// Tests run in order on one database; the Retry flow changes the data it works on.
test.describe.configure({ mode: 'serial' });

test('home loads with the demo data', async ({ page }) => {
  await page.goto('/home');
  await expect(page.getByText('Needs you')).toBeVisible();
  await expect(page.getByText('Recent meetings')).toBeVisible();
  await expect(page.getByRole('link', { name: /Release planning/ }).first()).toBeVisible();
});

test('release planning report: Recap, Transcript and People tabs', async ({ page }) => {
  await page.goto('/meetings');
  await page
    .getByRole('link', { name: /Release planning/ })
    .first()
    .click();
  await page.waitForURL(/\/meetings\/[0-9a-f-]+/);

  const recap = page.getByRole('tab', { name: 'Recap' });
  await expect(recap).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: /Release planning/ }).first()).toBeVisible();

  await page.getByRole('tab', { name: 'Transcript' }).click();
  await expect(page.getByRole('tab', { name: 'Transcript' })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  await expect(page.locator('main button', { hasText: /^\s*0?0:\d\d/ }).first()).toBeVisible();

  await page.getByRole('tab', { name: 'People' }).click();
  await expect(page.getByRole('tab', { name: 'People' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByText(/Maya Chen/).first()).toBeVisible();
});

test('tick a follow-up and the open count drops', async ({ page }) => {
  await page.goto('/follow-ups');
  await page.getByRole('button', { name: 'Everyone' }).click();
  const boxes = page.getByRole('checkbox');
  await expect(boxes.first()).toBeVisible();
  const before = await boxes.count();
  const box = boxes.first();
  await expect(box).not.toBeChecked();
  const done = page.waitForResponse(
    (r) => r.url().includes('/api/v1/follow-ups/') && r.request().method() === 'PATCH',
  );
  await box.check();
  expect((await done).ok()).toBe(true);
  await expect(box).toBeChecked();

  // The state is saved: after a reload the item is no longer in the open list.
  await page.reload();
  await page.getByRole('button', { name: 'Everyone' }).click();
  await expect(page.getByRole('checkbox')).toHaveCount(before - 1);
});

test('Ask "migration plan" cites a meeting and a document; the document opens at the section', async ({
  page,
}) => {
  await page.goto('/ask');
  await page.locator('textarea').fill('migration plan');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();

  const sources = page.getByRole('list', { name: 'Sources' });
  await expect(sources).toBeVisible({ timeout: 30_000 });
  await expect(sources.locator('a[href^="/meetings/"]').first()).toBeVisible();
  const docLink = sources.locator('a[href^="/documents/"]').first();
  await expect(docLink).toBeVisible();

  await docLink.click();
  await page.waitForURL(/\/documents\/[0-9a-f-]+/);
  const cited = page.locator('li[aria-current="location"]');
  await expect(cited).toBeVisible();
  await expect(cited).toContainText('Cited by Ask');
  await expect(page.getByRole('note')).toContainText('Ask cited this document');
});

test('Retry on an incomplete meeting turns it Ready without a reload', async ({ page }) => {
  await page.goto('/meetings');
  await page.getByRole('tab', { name: /Incomplete/ }).click();
  const retry = page.getByRole('button', { name: /^Retry /, exact: false });
  await expect(retry).toHaveCount(1);
  await expect(page.getByText('Transcription failed.')).toBeVisible();
  const readyBefore = Number(
    (await page.getByRole('tab', { name: /^Ready/ }).innerText()).replace(/\D/g, ''),
  );

  await retry.click();
  // No reload: the list refreshes itself while the worker runs the pipeline.
  await expect(
    page.getByRole('tab', { name: new RegExp(`^Ready\\s*${readyBefore + 1}`) }),
  ).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole('tab', { name: /^Incomplete\s*0?$/ })).toBeVisible();
});

test('create and revoke an access token', async ({ page }) => {
  await page.goto('/settings/tokens');
  const name = 'E2E token';
  await page.getByLabel('Token name').fill(name);
  await page.getByRole('button', { name: 'Create token' }).click();

  await expect(page.getByRole('button', { name: 'Done' })).toBeVisible();
  const secret = (await page.locator('body').innerText()).match(/rcz_\S+/)?.[0];
  expect(secret).toBeTruthy();
  await page.getByRole('button', { name: 'Done' }).click();
  await expect(page.locator('body')).not.toContainText(secret as string);

  const row = page.getByRole('listitem').filter({ hasText: name });
  await expect(row).toBeVisible();
  await page.getByRole('button', { name: `Revoke ${name}` }).click();
  await page.getByRole('button', { name: 'Revoke token' }).click();
  await expect(page.getByText(`Revoked ${name}`)).toBeVisible();
  await expect(row).toHaveCount(0);
});
