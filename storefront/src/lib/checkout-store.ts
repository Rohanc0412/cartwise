// The checkout of this tab. It is in sessionStorage, so that a reload continues the same hold and,
// above all, the same payment attempt. Card numbers are never in it.

import { useSyncExternalStore } from "react";

import type { components } from "@/lib/api/commerce-api";
import type { Details, ShippingAddress } from "@/lib/checkout-form";

type Schemas = components["schemas"];

export type Hold = {
  checkout: Schemas["CheckoutHolds"];
  /** Times of the clock of this computer, in milliseconds. */
  startedAt: number;
  endsAt: number;
  /** By product; the API sends no photos of held items. */
  images: Record<string, string | null>;
  /** The cart has changed since, so the next visit of the checkout needs a new hold. */
  outdated?: true;
};

/** One press of Pay. Every retry sends the same key and body, until there is a final answer. */
export type Attempt = { key: string; request: Schemas["CheckoutRequest"]; card: string };

/** The answer to a payment: what the order page shows until the API has sent the order. */
export type OrderRecord = {
  order: Schemas["PlacedOrder"];
  address: ShippingAddress;
  images: Hold["images"];
};

export type CheckoutState = {
  hold: Hold | null;
  details: Details | null;
  /** Set while it is not known whether the payment went through. */
  attempt: Attempt | null;
  /** Newest first; only those of this tab. */
  orders: OrderRecord[];
};

const KEY = "cartwise:checkout";
const EMPTY: CheckoutState = { hold: null, details: null, attempt: null, orders: [] };

let state: CheckoutState | undefined;
const listeners = new Set<() => void>();

function load(): CheckoutState {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Partial<CheckoutState> | null;
    return { ...EMPTY, ...saved };
  } catch {
    return EMPTY;
  }
}

export function getCheckout(): CheckoutState {
  return (state ??= load());
}

export function setCheckout(change: Partial<CheckoutState>) {
  state = { ...getCheckout(), ...change };
  try {
    sessionStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // Storage can be blocked or full; the checkout then lasts until a reload.
  }
  listeners.forEach((listener) => listener());
}

/** After a sign-out: nothing of the shopper stays in the tab. */
export const forgetCheckout = () => setCheckout(EMPTY);

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Null on the server and during hydration, when the state is not known yet. */
export const useCheckoutState = () => useSyncExternalStore(subscribe, getCheckout, () => null);
