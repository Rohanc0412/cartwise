"use client";

import { Trash2Icon } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { formatPrice, Price } from "@/components/price";
import { ProductPhoto } from "@/components/product-photo";
import { QuantityStepper } from "@/components/quantity-stepper";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { Cart, CartItem } from "@/lib/cart";
import { cn } from "@/lib/utils";

const LINE = "flex gap-4 py-4";
const PHOTO = "relative size-16 shrink-0 overflow-hidden rounded-md bg-mat sm:size-20";

type CartLineProps = {
  item: CartItem;
  /** Why the quantity is not what the shopper asked for. */
  message?: string;
  onQuantity: (quantity: number) => void;
  onRemove: () => void;
  /** Runs when the shopper follows the link to the product. */
  onNavigate?: () => void;
};

export function CartLine({ item, message, onQuantity, onRemove, onNavigate }: CartLineProps) {
  const soldOut = item.stock_status === "sold_out";
  return (
    <li className={LINE}>
      <div className={cn(PHOTO, soldOut && "[&_img]:opacity-60")}>
        <ProductPhoto src={item.image_url} alt="" sizes="5rem" thumbnail />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="flex items-start justify-between gap-4">
          <Link
            href={`/p/${item.product_id}`}
            onClick={onNavigate}
            className="line-clamp-2 rounded-sm text-sm leading-5 font-medium underline-offset-4 focus-ring hover:underline"
          >
            {item.title}
          </Link>
          {soldOut ? (
            <span className="shrink-0 text-sm font-medium text-destructive">Sold out</span>
          ) : (
            <div className="flex shrink-0 flex-col items-end gap-1 pt-0.5">
              <Price amount={item.line_total} size="sm" />
              {item.quantity > 1 && (
                <span className="text-xs text-muted-foreground tabular-nums">
                  {formatPrice(item.price)} each
                </span>
              )}
            </div>
          )}
        </div>
        <div className="flex items-center justify-between gap-4">
          {soldOut ? (
            <span className="text-sm text-muted-foreground">Quantity {item.quantity}</span>
          ) : (
            <QuantityStepper
              value={item.quantity}
              onValueChange={onQuantity}
              productTitle={item.title}
            />
          )}
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Remove ${item.title}`}
            onClick={onRemove}
            // The icon, and not the edge of the button, lines up with the prices.
            className="-mr-3 text-muted-foreground"
          >
            <Trash2Icon aria-hidden />
          </Button>
        </div>
        {/* Always there, because screen readers only notice changes inside of it. */}
        <p role="status" className="text-sm text-warning empty:-mt-3">
          {message}
        </p>
      </div>
    </li>
  );
}

type CartLinesProps = {
  cart: Cart;
  /** Renders a CartLine. */
  children: (item: CartItem) => ReactNode;
};

/** The items that can be bought, then those that sold out. */
export function CartLines({ cart, children }: CartLinesProps) {
  return (
    <div className="flex flex-col gap-6">
      {cart.items.length > 0 && (
        <ul aria-label="Items in your cart" className="divide-y border-y">
          {cart.items.map(children)}
        </ul>
      )}
      {cart.sold_out_items.length > 0 && (
        <section aria-label="Sold out" className="flex flex-col gap-3">
          <div className="flex flex-col gap-1">
            <h2 className="text-base font-semibold">Sold out since you added them</h2>
            <p className="text-sm text-muted-foreground">
              Not part of the subtotal or of your order.
            </p>
          </div>
          <ul className="divide-y border-y">{cart.sold_out_items.map(children)}</ul>
        </section>
      )}
    </div>
  );
}

export function CartLinesSkeleton() {
  return (
    <div role="status" className="divide-y border-y">
      <span className="sr-only">Loading your cart</span>
      {[0, 1].map((line) => (
        <div key={line} className={LINE}>
          <Skeleton className="size-16 shrink-0 rounded-md sm:size-20" />
          <div className="flex flex-1 flex-col gap-3">
            <Skeleton className="h-10" />
            <Skeleton className="h-10 w-32" />
          </div>
        </div>
      ))}
    </div>
  );
}
