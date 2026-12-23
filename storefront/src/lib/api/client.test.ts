import { afterEach, expect, test, vi } from "vitest";

import { ApiError, commerceApi, unwrap } from "@/lib/api/client";

afterEach(() => vi.unstubAllGlobals());

function answerWith(answer: () => Promise<Response>) {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(answer);
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function getProduct() {
  return unwrap(
    commerceApi.GET("/products/{product_id}", { params: { path: { product_id: "a/b" } } }),
  );
}

const schemaBody = JSON.stringify({ error: { code: "product_not_found", message: "No product" } });

test.each([
  ["the error schema", 404, schemaBody, "product_not_found", "No product"],
  ["a page of a proxy", 502, "<h1>Bad Gateway</h1>", "unknown_error", "The API answered with status 502"],
  ["another JSON format", 422, '{"detail": []}', "unknown_error", "The API answered with status 422"],
  ["an empty body", 500, "", "unknown_error", "The API answered with status 500"],
])("an error answer with %s becomes an ApiError", async (_name, status, body, code, message) => {
  answerWith(async () => new Response(body, { status }));

  const error = await getProduct().catch((reason: unknown) => reason);

  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ status, code, message });
});

test.each([
  ["no connection", new TypeError("fetch failed"), "network_error"],
  ["no answer in time", new DOMException("Too slow", "TimeoutError"), "timeout"],
])("%s becomes an ApiError without a status", async (_name, cause, code) => {
  answerWith(() => Promise.reject(cause));

  await expect(getProduct()).rejects.toMatchObject({ name: "ApiError", status: null, code, cause });
});

test("a request that the caller cancels stays an AbortError", async () => {
  answerWith(() => Promise.reject(new DOMException("Cancelled", "AbortError")));

  await expect(getProduct()).rejects.toMatchObject({ name: "AbortError" });
});

test("a success returns the data, from the default address", async () => {
  const fetch = answerWith(async () => Response.json({ id: "a/b" }));

  await expect(getProduct()).resolves.toEqual({ id: "a/b" });
  expect(fetch.mock.calls[0][0].url).toBe("http://127.0.0.1:8101/products/a%2Fb");
});
