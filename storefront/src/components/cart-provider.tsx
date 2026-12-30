"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useRef, useState } from "react";

import {
  type CartActions,
  CartActionsContext,
  CartMessagesContext,
} from "@/components/cart-context";
import { CART_TOASTER, CartDrawer } from "@/components/cart-drawer";
import { toast } from "@/components/ui/toast";
import { ApiError } from "@/lib/api/client";
import { type CartEdit, type CartProduct, productOf } from "@/lib/cart";
import { cartWrite, getShownCart } from "@/lib/cart-queries";
import { getCheckout, setCheckout } from "@/lib/checkout-store";

/** What to tell the shopper about a change that failed. */
function explain(error: unknown, title: string): [string, string] {
  const code = error instanceof ApiError ? error.code : null;
  if (code === "sold_out") return [`Sold out: ${title}`, "There is none left right now."];
  if (code === "product_not_found" || code === "cart_item_not_found") {
    return ["The cart didn't change", `“${title}” is no longer there.`];
  }
  return ["The cart didn't change", "Check your connection and try again."];
}

/** Holds the actions of the cart, and the drawer that every page can open. */
export function CartProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Record<string, string>>({});
  // The buttons that open the drawer are all over the store, so this remembers which one it was.
  const opener = useRef<Element | null>(null);
  const isOpen = useRef(false);
  const { mutateAsync } = useMutation(cartWrite(client));

  function changeOpen(next: boolean) {
    if (next && !isOpen.current) opener.current = document.activeElement;
    isOpen.current = next;
    setOpen(next);
  }

  // Everything below only uses refs, setters and the client, which never change.
  const [actions] = useState<CartActions>(() => {
    const toaster = () => (isOpen.current ? { toasterId: CART_TOASTER } : {});

    async function write(edit: CartEdit) {
      const { id } = edit.product;
      const say = (message?: string | null) =>
        setMessages((messages) => ({ ...messages, [id]: message ?? "" }));
      say(null);
      const result = await mutateAsync(edit);
      say(result.message);
      const { hold } = getCheckout();
      if (hold) setCheckout({ hold: { ...hold, outdated: true } });
    }

    function change(edit: CartEdit, title: string, onSuccess?: () => void) {
      write(edit).then(onSuccess, (error: unknown) => {
        const [text, description] = explain(error, title);
        toast.error(text, { description, ...toaster() });
      });
    }

    function send(product: CartProduct, quantity: number) {
      const inCart = getShownCart(client)?.items.find((item) => item.product_id === product.id);
      const total = (inCart?.quantity ?? 0) + quantity;
      change({ kind: "add", product, quantity, total }, product.title);
    }

    return {
      openCart: () => changeOpen(true),
      add: (product, quantity) => {
        send(product, quantity);
        changeOpen(true);
      },
      setQuantity: (item, quantity) => {
        if (quantity === item.quantity) return;
        change({ kind: "update", product: productOf(item), quantity }, item.title);
      },
      remove: (item) => {
        const product = productOf(item);
        change({ kind: "remove", product }, item.title, () => {
          const undo = { label: "Undo", onClick: () => send(product, item.quantity) };
          toast("Removed from your cart", {
            description: item.title,
            // A sold-out product cannot be added again.
            action: item.stock_status === "sold_out" ? undefined : undo,
            ...toaster(),
          });
        });
      },
      write,
    };
  });

  return (
    <CartActionsContext value={actions}>
      <CartMessagesContext value={messages}>
        {children}
        <CartDrawer
          open={open}
          onOpenChange={changeOpen}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (opener.current instanceof HTMLElement) opener.current.focus();
          }}
        />
      </CartMessagesContext>
    </CartActionsContext>
  );
}
