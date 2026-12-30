"use client";

import { ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import type { MouseEvent } from "react";

import { useCartActions } from "@/components/cart-context";
import { Button } from "@/components/ui/button";
import { countUnits, formatUnits } from "@/lib/cart";
import { useCart } from "@/lib/cart-queries";

/** In the header: opens the drawer. In a new tab, or where the cart is the page, it is a link. */
export function CartButton() {
  const { cart } = useCart();
  const { openCart } = useCartActions();
  const units = cart && countUnits(cart.items);

  function onClick(event: MouseEvent) {
    const elsewhere = event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
    // The drawer would let the shopper change a cart that is on hold in the checkout.
    if (elsewhere || ["/cart", "/checkout"].includes(window.location.pathname)) return;
    event.preventDefault();
    openCart();
  }

  return (
    <Button asChild variant="ghost" size="icon" className="relative [&_svg]:size-5">
      <Link
        href="/cart"
        prefetch={false}
        onClick={onClick}
        aria-label={units === undefined ? "Cart" : `Cart, ${formatUnits(units)}`}
      >
        <ShoppingCartIcon aria-hidden />
        {units !== undefined && units > 0 && (
          <span
            aria-hidden
            className="absolute top-1 right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-foreground px-1 text-xs leading-none text-background tabular-nums"
          >
            {units > 99 ? "99+" : units}
          </span>
        )}
      </Link>
    </Button>
  );
}
