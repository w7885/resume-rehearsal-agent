import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/browser',
  outputDir: '../.local/browser-results',
  workers: 1,
  retries: 0,
  use: { baseURL: 'http://127.0.0.1:5185', headless: true, screenshot: 'only-on-failure' },
  webServer: {
    command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5185 --strictPort',
    url: 'http://127.0.0.1:5185/tests/browser/feedback.html',
    reuseExistingServer: !process.env.CI,
  },
});
