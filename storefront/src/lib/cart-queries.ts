// Requests about the cart; only for the browser, which holds the session cookie.

import {
  mutationOptions,
  type QueryClient,
  queryOptions,
  useMutationState,
  useQuery,
} from "@tanstack/react-query";
import { useMemo } from "react";

import { sessionApi, unwrap } from "@/lib/api/client";
import { applyEdits, type Cart, type CartEdit } from "@/lib/cart";
import { forgetOrders } from "@/lib/order-queries";
import { meQuery, SESSION_SCOPE, waitForSession } from "@/lib/session-queries";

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

const CART_WRITE = ["cart-write"];

async function sendEdit(edit: CartEdit): Promise<{ cart: Cart; message?: string | null }> {
  const { id } = edit.product;
  const params = { path: { product_id: id } };
  switch (edit.kind) {
    case "add": {
      const body = { product_id: id, quantity: edit.quantity };
      return unwrap(sessionApi.POST("/cart/items", { body }));
    }
    case "update": {
      const body = { quantity: edit.quantity };
      return unwrap(sessionApi.PATCH("/cart/items/{product_id}", { params, body }));
    }
    case "remove":
      return { cart: await unwrap(sessionApi.DELETE("/cart/items/{product_id}", { params })) };
  }
}

/**
 * A change of the cart. While it is pending, useCart shows its result; when it fails, that goes away
 * by itself, so there is nothing to roll back.
 */
export const cartWrite = (client: QueryClient) =>
  mutationOptions({
    mutationKey: CART_WRITE,
    // One after the other, in the order of the clicks, and never during a sign-in or sign-out.
    scope: SESSION_SCOPE,
    // Without a connection, fail at once instead of waiting in silence.
    networkMode: "always",
    mutationFn: async (edit: CartEdit) => {
      await waitForSession(client);
      return sendEdit(edit);
    },
    onSuccess: async ({ cart }) => {
      // An answer that was on its way can be older than this one.
      await client.cancelQueries({ queryKey: cartQuery.queryKey });
      client.setQueryData(cartQuery.queryKey, cart);
    },
    // After a timeout, the change may have reached the server.
    onError: () => void client.invalidateQueries({ queryKey: cartQuery.queryKey }),
  });

const PENDING_WRITES = { mutationKey: CART_WRITE, status: "pending" as const };

/** The cart that the shopper sees now, with the changes that are on their way. */
export function getShownCart(client: QueryClient): Cart | undefined {
  const cart = client.getQueryData(cartQuery.queryKey);
  const pending = client.getMutationCache().findAll(PENDING_WRITES);
  return cart && applyEdits(cart, pending.map(({ state }) => state.variables as CartEdit));
}

export function useCart() {
  const { data, isError, isFetching, refetch } = useQuery(cartQuery);
  const edits = useMutationState({
    filters: PENDING_WRITES,
    select: ({ state }) => state.variables as CartEdit,
  });
  const cart = useMemo(() => data && applyEdits(data, edits), [data, edits]);
  return { cart, isError, isFetching, refetch };
}

/** Resolves when no change of the cart is on its way. */
export function cartWritesDone(client: QueryClient): Promise<void> {
  const done = () => client.isMutating({ mutationKey: CART_WRITE }) === 0;
  return new Promise((resolve) => {
    if (done()) return resolve();
    const unsubscribe = client.getMutationCache().subscribe(() => {
      if (!done()) return;
      unsubscribe();
      resolve();
    });
  });
}

/** After a sign-out: forget the old visitor at once, then load the new guest and their cart. */
export function becomeGuest(client: QueryClient) {
  client.setQueryData(meQuery.queryKey, { shopper: null });
  // Not resetQueries: it would load the cart now, and the next line would interrupt that.
  client.getQueryCache().find({ queryKey: cartQuery.queryKey })?.reset();
  forgetOrders(client);
  void client.invalidateQueries({ queryKey: meQuery.queryKey });
}
