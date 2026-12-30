// The requests of the checkout, and when to repeat them.

import type { QueryClient } from "@tanstack/react-query";

import { ApiError, sessionApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/commerce-api";
import { cartQuery, cartWritesDone } from "@/lib/cart-queries";
import { type Attempt, getCheckout, type Hold, setCheckout } from "@/lib/checkout-store";
import { waitForSession } from "@/lib/session-queries";

type ShortItem = components["schemas"]["ShortItem"];
type PlacedOrder = components["schemas"]["PlacedOrder"];

const TRIES = 3;
const FIRST_WAIT_MS = 500;
const LONGEST_WAIT_MS = 2_000;

const isInProgress = (error: unknown) =>
  error instanceof ApiError && error.code === "checkout_in_progress";

/** True when the server may or may not have done the work: no answer, or a temporary error. */
export const isUnclear = (error: unknown) =>
  error instanceof ApiError &&
  (error.status === null || error.status >= 500 || isInProgress(error));

/** Repeats a request that is safe to repeat, while its result is unclear. */
async function repeat<T>(send: () => Promise<T>): Promise<T> {
  let wait = FIRST_WAIT_MS;
  let failures = 0;
  for (;;) {
    try {
      return await send();
    } catch (error) {
      if (!isUnclear(error)) throw error;
      // "In progress" always ends with an answer: the server gives up a dead request after 60 s.
      if (!isInProgress(error) && ++failures >= TRIES) throw error;
    }
    await new Promise((resolve) => setTimeout(resolve, wait));
    wait = Math.min(wait * 2, LONGEST_WAIT_MS);
  }
}

/** When the hold ends on the clock of this computer, which can differ from that of the server. */
export function localEnd(expiresAt: string, dateHeader: string | null, now: number): number {
  const sent = Date.parse(dateHeader ?? "");
  // The header has no milliseconds. Ending up to a second early is better than too late.
  const serverNow = Number.isNaN(sent) ? now : sent + 1_000;
  return now + Date.parse(expiresAt) - serverNow;
}

async function hold(client: QueryClient): Promise<Hold> {
  // The hold must include a change that the shopper made just before.
  await cartWritesDone(client);
  await waitForSession(client);
  const { checkout, date } = await repeat(async () => {
    const request = sessionApi.POST("/checkout/holds");
    const checkout = await unwrap(request);
    return { checkout, date: (await request).response.headers.get("date") };
  });
  const now = Date.now();
  const cart = client.getQueryData(cartQuery.queryKey);
  return {
    checkout,
    startedAt: now,
    endsAt: localEnd(checkout.expires_at, date, now),
    images: Object.fromEntries(
      (cart?.items ?? []).map(({ product_id, image_url }) => [product_id, image_url]),
    ),
  };
}

let starting: Promise<Hold> | null = null;

/**
 * Puts the cart on hold. Calls at the same time share one request: a second one would release the
 * first hold, and the answers could arrive in the wrong order.
 */
export function startCheckout(client: QueryClient): Promise<Hold> {
  starting ??= hold(client).finally(() => {
    starting = null;
  });
  return starting;
}

/** What is missing, when that is why the checkout could not start. */
export function shortItemsOf(error: unknown): ShortItem[] {
  if (!(error instanceof ApiError) || !error.detail || !("short_items" in error.detail)) return [];
  return error.detail.short_items as ShortItem[];
}

/** Sends the payment until there is a final answer, always with the key of the attempt. */
export function placeOrder({ key, request }: Attempt): Promise<PlacedOrder> {
  const params = { header: { "idempotency-key": key } };
  return repeat(() => unwrap(sessionApi.POST("/checkout", { params, body: request })));
}

/** Gives the stock back. When this fails, the hold ends by itself. */
export async function cancelCheckout(checkoutId: string): Promise<void> {
  const params = { path: { checkout_id: checkoutId } };
  await unwrap(sessionApi.POST("/checkout/{checkout_id}/cancel", { params })).catch(() => {});
}

/** When the shopper backs out. A payment that is still unclear keeps its hold. */
export async function abandonCheckout(): Promise<void> {
  const { hold, attempt } = getCheckout();
  if (!hold || attempt) return;
  setCheckout({ hold: null });
  await cancelCheckout(hold.checkout.checkout_id);
}
