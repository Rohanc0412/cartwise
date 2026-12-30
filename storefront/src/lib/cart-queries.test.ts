import { MutationObserver, QueryClient, QueryObserver } from "@tanstack/react-query";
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

import type { Cart, CartEdit, CartProduct } from "@/lib/cart";
import { becomeGuest, cartQuery, cartWrite, getShownCart } from "@/lib/cart-queries";
import { type Order, orderQuery } from "@/lib/order-queries";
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

const gloves: CartProduct = { id: "GLOVES", title: "Gloves", price: "19.99", image_url: null };
const add = (total: number): CartEdit => ({ kind: "add", product: gloves, quantity: 1, total });
const write = (edit: CartEdit) => new MutationObserver(client, cartWrite(client)).mutate(edit);

function cartWith(quantity: number): Cart {
  const { id: product_id, title, price, image_url } = gloves;
  const line_total = (quantity * 19.99).toFixed(2);
  const stock_status = "in_stock";
  const item = { product_id, title, price, image_url, stock_status, quantity, line_total } as const;
  return { items: [item], sold_out_items: [], subtotal: line_total };
}
const shownQuantity = () => getShownCart(client)?.items[0]?.quantity;

test("a write waits for the session, and its answer becomes the cart without a new request", async () => {
  const done = write(add(1));
  await settle();
  expect(paths()).toEqual([ME]);

  requests[0].answer(Response.json({ shopper: null }));
  await vi.waitFor(() => expect(paths()).toEqual([ME, `${CART}/items`]));
  requests[1].answer(Response.json({ product_id: "GLOVES", quantity: 1, cart: cartWith(1) }));
  await done;

  expect(client.getQueryData(cartQuery.queryKey)).toEqual(cartWith(1));
  await settle();
  expect(requests).toHaveLength(2);
});

test("writes run in order, and an early answer does not undo a later change on the screen", async () => {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  client.setQueryData(cartQuery.queryKey, emptyCart);
  const writes = [write(add(1)), write(add(2))];
  await settle();
  expect(requests).toHaveLength(1);
  expect(shownQuantity()).toBe(2);

  requests[0].answer(Response.json({ cart: cartWith(1) }));
  await vi.waitFor(() => expect(requests).toHaveLength(2));
  expect(shownQuantity()).toBe(2);
  requests[1].answer(Response.json({ cart: cartWith(2) }));
  await Promise.all(writes);
  expect(client.getQueryData(cartQuery.queryKey)).toEqual(cartWith(2));
});

test("a failed write leaves the cart as it was", async () => {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  client.setQueryData(cartQuery.queryKey, cartWith(1));
  const done = write(add(2));
  await settle();
  expect(shownQuantity()).toBe(2);

  const error = { code: "sold_out", message: "This product is sold out" };
  requests[0].answer(Response.json({ error }, { status: 409 }));
  await expect(done).rejects.toMatchObject({ code: "sold_out" });
  expect(shownQuantity()).toBe(1);
});

test("a cart that was asked for before a write does not replace the newer one", async () => {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  const old = loadCart().catch(() => {});
  await settle();
  requests[0].answer(Response.json({ shopper: null }));
  await vi.waitFor(() => expect(paths()).toEqual([ME, CART]));

  const done = write(add(1));
  await vi.waitFor(() => expect(requests).toHaveLength(3));
  requests[2].answer(Response.json({ cart: cartWith(1) }));
  await done;
  requests[1].answer(Response.json(emptyCart));
  await old;
  expect(client.getQueryData(cartQuery.queryKey)).toEqual(cartWith(1));
});

test("after a sign-out the old cart is gone at once, and the new one is loaded once", async () => {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  client.setQueryData(cartQuery.queryKey, cartWith(2));
  // Like the header, which shows both.
  const stops = [
    new QueryObserver(client, { ...meQuery, refetchOnMount: false }).subscribe(() => {}),
    new QueryObserver(client, { ...cartQuery, refetchOnMount: false }).subscribe(() => {}),
  ];

  const { queryKey: orderKey } = orderQuery("o1");
  client.setQueryData(orderKey, { order_id: "o1" } as Order);
  becomeGuest(client);
  expect(client.getQueryData(orderKey)).toBeUndefined();
  expect(client.getQueryData(cartQuery.queryKey)).toBeUndefined();
  await settle();
  expect(paths()).toEqual([ME]);
  requests[0].answer(Response.json({ shopper: null }));
  await vi.waitFor(() => expect(paths()).toEqual([ME, CART]));
  requests[1].answer(Response.json(emptyCart));
  await vi.waitFor(() => expect(client.getQueryData(cartQuery.queryKey)).toEqual(emptyCart));
  expect(requests).toHaveLength(2);
  stops.forEach((stop) => stop());
});
