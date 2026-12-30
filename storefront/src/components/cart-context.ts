"use client";

import { createContext, use } from "react";

import type { CartEdit, CartItem, CartProduct } from "@/lib/cart";

export type CartActions = {
  openCart: () => void;
  /** Adds a product and shows it in the drawer. */
  add: (product: CartProduct, quantity: number) => void;
  setQuantity: (item: CartItem, quantity: number) => void;
  /** Removes an item and offers to bring it back. */
  remove: (item: CartItem) => void;
  /** Sends a change without any message; rejects when it fails. */
  write: (edit: CartEdit) => Promise<void>;
};

export const CartActionsContext = createContext<CartActions | null>(null);
/** What the server said about the last change of each product, by id. */
export const CartMessagesContext = createContext<Record<string, string>>({});

export function useCartActions(): CartActions {
  const actions = use(CartActionsContext);
  if (!actions) throw new Error("useCartActions needs a CartProvider");
  return actions;
}

export const useCartMessages = () => use(CartMessagesContext);
