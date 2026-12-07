import { expect, test as setup } from '@playwright/test';

// Signs in once with the developer sign-in and saves the session for the other tests.
setup('sign in with the developer sign-in', async ({ page }) => {
  await page.goto('/');
  await page.locator('input[type=email]').fill('demo@recapz.local');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForURL('**/home');
  await expect(page.getByText('Recent meetings')).toBeVisible();
  await page.context().storageState({ path: 'e2e/.auth/state.json' });
});
