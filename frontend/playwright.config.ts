import { defineConfig, devices } from '@playwright/test';

// Browser: the bundled Chromium by default (what CI installs). To use a system Chrome
// instead, set E2E_CHROME_PATH=/usr/bin/google-chrome (or E2E_CHROME_CHANNEL=chrome).
const executablePath = process.env.E2E_CHROME_PATH || undefined;
const channel = process.env.E2E_CHROME_CHANNEL || undefined;

export default defineConfig({
  testDir: './e2e',
  testMatch: /.*\.(spec|setup)\.ts/,
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  use: {
    baseURL: 'http://localhost:5173',
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    channel,
    launchOptions: { executablePath },
  },
  projects: [
    { name: 'setup', testMatch: /auth\.setup\.ts/ },
    {
      name: 'chromium',
      dependencies: ['setup'],
      testMatch: /.*\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1440, height: 900 },
        storageState: 'e2e/.auth/state.json',
      },
    },
  ],
  webServer: [
    {
      // Resets and seeds the E2E database, then runs the worker and the API (fake providers).
      command: 'bash e2e/support/start-backend.sh',
      url: 'http://127.0.0.1:8000/api/v1/health/ready',
      reuseExistingServer: false,
      timeout: 180_000,
      stdout: 'pipe',
      stderr: 'pipe',
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5173 --strictPort',
      url: 'http://localhost:5173',
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
