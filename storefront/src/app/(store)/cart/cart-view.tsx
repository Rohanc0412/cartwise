"use client";

import { ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import { useRef } from "react";

import { CartLine, CartLines, CartLinesSkeleton } from "@/components/cart-lines";
import { useCartActions, useCartMessages } from "@/components/cart-context";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Price } from "@/components/price";
import { Button } from "@/components/ui/button";
import { countUnits, formatUnits } from "@/lib/cart";
import { useCart } from "@/lib/cart-queries";

export function CartView() {
  const { cart, isFetching, refetch } = useCart();
  const { setQuantity, remove } = useCartActions();
  const messages = useCartMessages();
  const heading = useRef<HTMLHeadingElement>(null);

  let content;
  if (!cart) {
    content = isFetching ? (
      <div className="max-w-2xl">
        <CartLinesSkeleton />
      </div>
    ) : (
      <ErrorState title="Your cart didn't load" onRetry={() => void refetch()} />
    );
  } else if (cart.items.length + cart.sold_out_items.length === 0) {
    content = (
      <EmptyState
        icon={ShoppingCartIcon}
        title="Your cart is empty"
        description="Products that you add appear here."
        action={
          <Button asChild>
            <Link href="/">Find something to buy</Link>
          </Button>
        }
      />
    );
  } else {
    content = (
      <div className="grid items-start gap-8 lg:grid-cols-3 lg:gap-12">
        <div className="lg:col-span-2">
          <CartLines cart={cart}>
            {(item) => (
              <CartLine
                key={item.product_id}
                item={item}
                message={messages[item.product_id]}
                onQuantity={(quantity) => setQuantity(item, quantity)}
                onRemove={() => {
                  // The button goes away with its line, and the focus with it.
                  heading.current?.focus();
                  remove(item);
                }}
              />
            )}
          </CartLines>
        </div>
        {cart.items.length > 0 && (
          <section
            aria-labelledby="summary-title"
            className="flex flex-col gap-4 rounded-lg bg-muted p-6"
          >
            <h2 id="summary-title" className="text-xl font-semibold">
              Summary
            </h2>
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-sm">Subtotal, {formatUnits(countUnits(cart.items))}</span>
              <Price amount={cart.subtotal} />
            </div>
            <Button asChild size="lg">
              <Link href="/checkout">Checkout</Link>
            </Button>
            <p className="text-sm text-muted-foreground">
              Your items are put on hold for you when you start the checkout.
            </p>
          </section>
        )}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-8">
      <h1
        ref={heading}
        tabIndex={-1}
        className="text-4xl leading-tight font-medium outline-none"
      >
        Your cart
      </h1>
      {content}
    </div>
  );
}
