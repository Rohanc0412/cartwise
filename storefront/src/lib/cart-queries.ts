// Requests about the cart; only for the browser, which holds the session cookie.

import { queryOptions } from "@tanstack/react-query";

import { sessionApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/commerce-api";
import { meQuery } from "@/lib/session-queries";

export type Cart = components["schemas"]["Cart"];

export const cartQuery = queryOptions({
  // Below the key of meQuery, so that signing in or out cancels both.
  queryKey: [...meQuery.queryKey, "cart"],
  queryFn: async ({ client, signal }): Promise<Cart> => {
    // Two first requests without a cookie would start two sessions. This joins the request of the
    // header when it is on its way, and otherwise sends one.
    await client.fetchQuery(meQuery);
    return unwrap(sessionApi.GET("/cart", { signal }));
  },
  // Prices and stock change.
  staleTime: 0,
});
