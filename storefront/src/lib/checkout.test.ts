import { QueryClient } from "@tanstack/react-query";
import { afterAll, afterEach, beforeEach, expect, test, vi } from "vitest";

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

import {
  abandonCheckout,
  localEnd,
  placeOrder,
  shortItemsOf,
  startCheckout,
} from "@/lib/checkout";
import {
  type Attempt,
  forgetCheckout,
  getCheckout,
  type Hold,
  setCheckout,
} from "@/lib/checkout-store";
import { meQuery } from "@/lib/session-queries";

const attempt: Attempt = {
  key: "key-1",
  card: "Visa ending in 4242",
  request: {
    checkout_id: "c1",
    payment_token: "pm_card_visa",
    email: "maya@example.com",
    shipping_address: { name: "M", line1: "1", city: "S", postal_code: "62701", country: "US" },
  },
};
const checkout = {
  checkout_id: "c1",
  expires_at: "2026-12-30T12:10:00Z",
  items: [],
  sold_out_items: [],
  total: "0.00",
};
const hold: Hold = { checkout, startedAt: 0, endsAt: 1, images: {} };

type Answer = () => Response;
let sent: { path: string; key: string | null; body: string }[];

/** Answers the requests in order; the last answer repeats. */
function answerWith(...answers: Answer[]) {
  sent = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    const answer = answers[Math.min(sent.length, answers.length - 1)];
    sent.push({
      path: new URL(request.url).pathname.replace("/api/commerce", ""),
      key: request.headers.get("idempotency-key"),
      body: await request.text(),
    });
    return answer();
  });
}

const fail = (status: number, code: string, fields = {}): Answer => () =>
  Response.json({ error: { code, message: "No", ...fields } }, { status });
const lost: Answer = () => {
  throw new TypeError("fetch failed");
};
const inProgress = fail(409, "checkout_in_progress");
const placed: Answer = () => Response.json({ order_id: "o1" }, { status: 201 });

beforeEach(() => {
  vi.useFakeTimers();
  forgetCheckout();
});
afterEach(() => vi.useRealTimers());
afterAll(() => vi.unstubAllGlobals());

async function settled<T>(promise: Promise<T>): Promise<T | Error> {
  const result = promise.catch((error: Error) => error);
  await vi.advanceTimersByTimeAsync(120_000);
  return result;
}

test("a payment in progress is asked for again, with the same key and body, until its answer", async () => {
  answerWith(...Array<Answer>(20).fill(inProgress), placed);

  expect(await settled(placeOrder(attempt))).toEqual({ order_id: "o1" });
  expect(sent).toHaveLength(21);
  expect(new Set(sent.map(({ key }) => key))).toEqual(new Set(["key-1"]));
  expect(new Set(sent.map(({ body }) => body)).size).toBe(1);
});

test.each<[string, Answer]>([
  ["a lost answer", lost],
  ["payment_timeout", fail(504, "payment_timeout")],
  ["payment_unavailable", fail(503, "payment_unavailable")],
])("%s is tried again, but not forever", async (_name, answer) => {
  answerWith(answer, placed);
  expect(await settled(placeOrder(attempt))).toEqual({ order_id: "o1" });

  answerWith(answer);
  expect(await settled(placeOrder(attempt))).toBeInstanceOf(Error);
  expect(sent).toHaveLength(3);
});

test.each<[string, Answer]>([
  ["payment_declined", fail(402, "payment_declined")],
  ["checkout_not_active", fail(409, "checkout_not_active")],
])("%s is final", async (code, answer) => {
  answerWith(answer);
  expect(await settled(placeOrder(attempt))).toMatchObject({ code });
  expect(sent).toHaveLength(1);
});

test("two starts at the same time put the cart on hold once", async () => {
  const client = new QueryClient();
  client.setQueryData(meQuery.queryKey, { shopper: null });
  answerWith(() => Response.json(checkout, { status: 201 }));

  const holds = await settled(Promise.all([startCheckout(client), startCheckout(client)]));
  expect(sent.map(({ path }) => path)).toEqual(["/checkout/holds"]);
  expect(holds).toMatchObject([{ checkout }, { checkout }]);
});

test("a hold ends when the server says, whatever the clock of the computer shows", () => {
  const end = "2026-12-30T12:10:00Z";
  const header = "Wed, 30 Dec 2026 12:00:00 GMT";
  const wrongClock = Date.parse("2026-12-30T15:00:00Z");
  // One second less, because the header has no milliseconds.
  expect(localEnd(end, header, wrongClock) - wrongClock).toBe(599_000);

  const now = Date.parse("2026-12-30T12:04:00Z");
  expect(localEnd(end, null, now)).toBe(Date.parse(end));
});

test("the short items come from the error of the API", async () => {
  const short_items = [{ product_id: "GLOVES", requested: 3, available: 1 }];
  const client = new QueryClient();
  client.setQueryData(meQuery.queryKey, { shopper: null });
  answerWith(fail(409, "out_of_stock", { short_items }));

  expect(shortItemsOf(await settled(startCheckout(client)))).toEqual(short_items);
  expect(shortItemsOf(new Error("Something else"))).toEqual([]);
});

test("backing out gives the stock back, but not during a payment that is still unclear", async () => {
  answerWith(() => new Response(null, { status: 204 }));
  setCheckout({ hold, attempt });
  await settled(abandonCheckout());
  expect(sent).toEqual([]);
  expect(getCheckout().hold).toBe(hold);

  setCheckout({ attempt: null });
  await settled(abandonCheckout());
  expect(sent.map(({ path }) => path)).toEqual(["/checkout/c1/cancel"]);
  expect(getCheckout().hold).toBeNull();
});
