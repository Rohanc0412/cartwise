import { QueryClient } from "@tanstack/react-query";
import { afterAll, beforeEach, expect, test, vi } from "vitest";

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

import { cartQuery } from "@/lib/cart-queries";
import { meQuery } from "@/lib/session-queries";

const ME = "/api/commerce/auth/me";
const CART = "/api/commerce/cart";
const emptyCart = { items: [], sold_out_items: [], subtotal: "0.00" };

let requests: { path: string; answer: (response: Response) => void }[];
let client: QueryClient;

beforeEach(() => {
  requests = [];
  client = new QueryClient();
  vi.stubGlobal(
    "fetch",
    (request: Request) =>
      new Promise<Response>((answer) => {
        requests.push({ path: new URL(request.url).pathname, answer });
      }),
  );
});

afterAll(() => vi.unstubAllGlobals());

const loadMe = (): Promise<unknown> => client.fetchQuery(meQuery);
const loadCart = (): Promise<unknown> => client.fetchQuery(cartQuery);
const paths = () => requests.map(({ path }) => path);

/** Long enough for every request that does not wait for an answer. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

test.each([
  ["the header asks first", [loadMe, loadCart]],
  ["the cart asks first", [loadCart, loadMe]],
])("a new visitor starts one session when %s", async (_name, loads) => {
  const loading = Promise.all(loads.map((load) => load()));
  await settle();
  expect(paths()).toEqual([ME]);

  requests[0].answer(Response.json({ shopper: null }));
  await vi.waitFor(() => expect(paths()).toEqual([ME, CART]));
  requests[1].answer(Response.json(emptyCart));

  expect(await loading).toContainEqual(emptyCart);
});

test("after a sign-out the cart waits for the new session", async () => {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  void client.fetchQuery(meQuery);
  const cart = client.fetchQuery(cartQuery);
  await settle();
  expect(paths()).toEqual([ME]);

  requests[0].answer(Response.json({ shopper: null }));
  await vi.waitFor(() => expect(paths()).toEqual([ME, CART]));
  requests[1].answer(Response.json(emptyCart));
  await expect(cart).resolves.toEqual(emptyCart);
});

test("without a session the cart is not asked for", async () => {
  const cart = client.fetchQuery(cartQuery);
  await vi.waitFor(() => expect(paths()).toEqual([ME]));
  const error = { code: "redis_unavailable", message: "Redis does not answer" };
  requests[0].answer(Response.json({ error }, { status: 503 }));

  await expect(cart).rejects.toMatchObject({ code: "redis_unavailable" });
  expect(paths()).toEqual([ME]);
});

test("cancelling the requests of a visitor includes the cart", async () => {
  client.setQueryData(cartQuery.queryKey, emptyCart);
  await client.invalidateQueries({ queryKey: meQuery.queryKey });

  // The sign-in and the sign-out cancel this key, so that no late answer sets an old cookie.
  expect(client.getQueryState(cartQuery.queryKey)?.isInvalidated).toBe(true);
});
