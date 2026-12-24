import { defineConfig } from "@playwright/test";

const baseURL = "http://localhost:3100";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  use: { baseURL },
  // Playwright empties the output folder of a project on every run. With one for each, both can run
  // at the same time, and the screenshots in test-results/shots stay.
  projects: [
    {
      name: "e2e",
      testMatch: "*.spec.ts",
      outputDir: "test-results/playwright-e2e",
      use: { trace: "retain-on-failure" },
    },
    { name: "shots", testMatch: "ui-shots.ts", outputDir: "test-results/playwright-shots" },
  ],
  // Uses the server of `make dev` if it runs, and otherwise starts one for the time of the tests.
  webServer: {
    command: "npm run dev",
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
