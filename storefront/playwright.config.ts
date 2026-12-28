import { defineConfig } from "@playwright/test";

const baseURL = "http://localhost:3100";

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  // All pages come from the one process of `next dev`, which uses about two cores however many the
  // machine has. The default, half the cores, makes requests wait in line there: with 16 workers a
  // page took 1.5 s (p95 3.2 s) instead of 0.3 s (p95 0.4 s) with 4. A test that opens several pages
  // then reaches the 5 s limit of expect, or searches reach their time limit in Postgres. More
  // workers save almost nothing: the suite took 43 s with 4, 38 s with 8 and 39 s with 16.
  workers: 4,
  use: { baseURL },
  // Playwright empties the output folder of a project on every run. With one for each, both can run
  // at the same time, and the screenshots in test-results/shots stay.
  projects: [
    // Runs before the tests. The screenshots do not need it: /design works without the APIs.
    { name: "apis", testMatch: "apis.setup.ts", outputDir: "test-results/playwright-apis" },
    {
      name: "e2e",
      dependencies: ["apis"],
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
