// Requests about orders; only for the browser, which holds the session cookie.

import { type QueryClient, queryOptions } from "@tanstack/react-query";

import { ApiError, sessionApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/commerce-api";
import { meQuery } from "@/lib/session-queries";

export type Order = components["schemas"]["OrderDetail"];

// Below the key of meQuery, so that signing in or out cancels these requests too.
const ORDERS = [...meQuery.queryKey, "order"];

/** An order of this session; null when there is none with this id, or it is somebody else's. */
export const orderQuery = (id: string) =>
  queryOptions({
    queryKey: [...ORDERS, id],
    queryFn: async ({ signal }): Promise<Order | null> => {
      const params = { path: { order_id: id } };
      try {
        return await unwrap(sessionApi.GET("/orders/{order_id}", { params, signal }));
      } catch (error) {
        // 422: the id in the address is not even a UUID.
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) return null;
        throw error;
      }
    },
    // Another tab may have signed out.
    staleTime: 0,
  });

/** After a sign-in, which cancels a request on its way. The orders of the session stay. */
export const reloadOrders = (client: QueryClient) =>
  client.invalidateQueries({ queryKey: ORDERS });

/** After a sign-out: nothing of the shopper stays in the tab. */
export function forgetOrders(client: QueryClient) {
  for (const query of client.getQueryCache().findAll({ queryKey: ORDERS })) query.reset();
}
