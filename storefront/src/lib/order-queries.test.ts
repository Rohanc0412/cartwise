import { QueryClient } from "@tanstack/react-query";
import { afterAll, expect, test, vi } from "vitest";

// The address of sessionApi is relative to the page, which Node does not have.
vi.hoisted(() => {
  const NodeRequest = globalThis.Request;
  vi.stubGlobal(
    "Request",
    class extends NodeRequest {
      constructor(input: RequestInfo | URL, init?: RequestInit) {
        super(typeof input === "string" ? new URL(input, "http://store.test") : input, init);
      }
    },
  );
});

import { orderQuery } from "@/lib/order-queries";

afterAll(() => vi.unstubAllGlobals());

const load = (status: number, body: object) => {
  vi.stubGlobal("fetch", async () => Response.json(body, { status }));
  return new QueryClient().fetchQuery({ ...orderQuery("o1"), retry: false });
};
const error = { error: { code: "some_code", message: "No" } };

test("an order that the session does not have is no failure", async () => {
  expect(await load(200, { order_id: "o1" })).toEqual({ order_id: "o1" });
  expect(await load(404, error)).toBeNull();
  expect(await load(422, error)).toBeNull();
  await expect(load(503, error)).rejects.toMatchObject({ status: 503 });
});
