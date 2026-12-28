import { afterEach, expect, test, vi } from "vitest";

const ENV_FILE = `
COMMERCE_API_URL=http://commerce.test
SEARCH_API_URL=http://search.test
POSTGRES_PASSWORD=secret-1
COMMERCE_API_KEY=secret-2
NEXT_PUBLIC_OTHER=secret-3
`;

// Stands in for the .env of the repository, however next.config.ts reads it.
vi.mock("node:fs", () => ({ existsSync: () => true, readFileSync: () => ENV_FILE }));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

async function loadConfig() {
  return (await import("../next.config")).default;
}

test("browser code gets the two API addresses and no other variable", async () => {
  vi.stubEnv("COMMERCE_API_URL", undefined);
  vi.stubEnv("SEARCH_API_URL", undefined);
  const before = new Set(Object.keys(process.env));

  const config = await loadConfig();

  expect(config.env).toEqual({
    NEXT_PUBLIC_COMMERCE_API_URL: "http://commerce.test",
    NEXT_PUBLIC_SEARCH_API_URL: "http://search.test",
  });
  expect(JSON.stringify(config)).not.toContain("secret-");
  // Next.js also puts every NEXT_PUBLIC_ variable of the process into browser code.
  const added = Object.keys(process.env).filter((name) => !before.has(name));
  expect(added.sort()).toEqual(["COMMERCE_API_URL", "SEARCH_API_URL"]);
});

test("the store passes requests for the session on to commerce-api", async () => {
  vi.stubEnv("COMMERCE_API_URL", undefined);

  expect(await (await loadConfig()).rewrites?.()).toEqual([
    { source: "/api/commerce/:path*", destination: "http://commerce.test/:path*" },
  ]);
});

test("a variable that is already set wins over the file", async () => {
  vi.stubEnv("COMMERCE_API_URL", "http://already.set");

  expect((await loadConfig()).env?.NEXT_PUBLIC_COMMERCE_API_URL).toBe("http://already.set");
});
