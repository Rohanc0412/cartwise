import { test as setup } from "@playwright/test";

const APIS = {
  "commerce-api": process.env.COMMERCE_API_URL ?? "http://127.0.0.1:8101",
  "search-api": process.env.SEARCH_API_URL ?? "http://127.0.0.1:8102",
};
const TIMEOUT_MS = 60_000;

/** Why the API is not ready, or null when it is. */
async function problem(url: string): Promise<string | null> {
  try {
    const response = await fetch(`${url}/ready`, { signal: AbortSignal.timeout(6_000) });
    return response.ok ? null : `answered ${response.status} ${await response.text()}`;
  } catch (error) {
    const { message, cause } = error as Error;
    return cause instanceof Error ? `${message} (${cause.message})` : message;
  }
}

// Right after its start, search-api loads its models, and searches can reach their time limit.
for (const [name, url] of Object.entries(APIS)) {
  setup(`${name} is ready`, async () => {
    setup.setTimeout(TIMEOUT_MS + 10_000);
    const deadline = Date.now() + TIMEOUT_MS;
    let last = await problem(url);
    while (last !== null) {
      if (Date.now() > deadline) {
        throw new Error(
          `${name} was not ready after ${TIMEOUT_MS / 1000} s: ${url}/ready ${last}. ` +
            "Start the services with `make infra-up` and `make dev`.",
        );
      }
      await new Promise((resolve) => setTimeout(resolve, 250));
      last = await problem(url);
    }
  });
}
