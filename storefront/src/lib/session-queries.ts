// Requests about the visitor; only for the browser, which holds the session cookie.

import { type QueryClient, queryOptions } from "@tanstack/react-query";

import { sessionApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/commerce-api";

export type Me = components["schemas"]["Me"];
export type Shopper = components["schemas"]["Shopper"];

const TURN_TIMEOUT_MS = 10_000;

/**
 * Tabs ask one after the other. Two tabs that a new visitor opens at once would both ask without a
 * cookie and start two sessions, and what the first one put into its cart would be lost.
 */
async function askWhoIsThere(signal: AbortSignal) {
  const ask = () => sessionApi.GET("/auth/me", { signal });
  // Browsers have locks only on https and localhost.
  if (!navigator.locks) return ask();
  const waiting = AbortSignal.any([signal, AbortSignal.timeout(TURN_TIMEOUT_MS)]);
  return navigator.locks.request("cartwise-session", { signal: waiting }, ask);
}

/**
 * Who the visitor is. The first request also starts the session of a new visitor, so every other
 * request that needs a session waits for this one.
 */
export const meQuery = queryOptions({
  queryKey: ["me"],
  queryFn: ({ signal }) => unwrap(askWhoIsThere(signal)),
  // Asks again when the shopper comes back to the tab: another tab may have signed in or out.
  staleTime: 0,
});

/**
 * Mutations in this scope run one after the other. A request that changes the cart must not overlap
 * a sign-in or sign-out: its late answer would show the cart of the old session.
 */
export const SESSION_SCOPE = { id: "session" };

/** For writes: resolves when the visitor has a session, without asking again when that is known. */
export const waitForSession = (client: QueryClient): Promise<Me> =>
  client.fetchQuery({ ...meQuery, staleTime: Infinity });

export const sampleShoppersQuery = queryOptions({
  queryKey: ["sample-shoppers"],
  queryFn: async ({ signal }) =>
    (await unwrap(sessionApi.GET("/auth/sample-shoppers", { signal }))).items,
});

export function signIn(shopperId: string): Promise<Me> {
  return unwrap(sessionApi.POST("/auth/sign-in", { body: { shopper_id: shopperId } }));
}

export async function signOut(): Promise<void> {
  await unwrap(sessionApi.POST("/auth/sign-out"));
}
