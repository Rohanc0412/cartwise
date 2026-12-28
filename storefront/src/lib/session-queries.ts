// Requests about the visitor; only for the browser, which holds the session cookie.

import { queryOptions } from "@tanstack/react-query";

import { sessionApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/commerce-api";

export type Me = components["schemas"]["Me"];
export type Shopper = components["schemas"]["Shopper"];

/** Who the visitor is. The first request also starts the session of a new visitor. */
export const meQuery = queryOptions({
  queryKey: ["me"],
  queryFn: ({ signal }) => unwrap(sessionApi.GET("/auth/me", { signal })),
  // Asks again when the shopper comes back to the tab: another tab may have signed in or out.
  staleTime: 0,
});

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
