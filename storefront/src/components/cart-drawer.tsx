"use client";

import { ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import type { ComponentProps } from "react";

import { CartLine, CartLines, CartLinesSkeleton } from "@/components/cart-lines";
import { useCartActions, useCartMessages } from "@/components/cart-context";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Price } from "@/components/price";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Toaster } from "@/components/ui/toast";
import { countUnits, formatUnits } from "@/lib/cart";
import { useCart } from "@/lib/cart-queries";

/** The id of the toaster inside the drawer, where the keyboard can reach its buttons. */
export const CART_TOASTER = "cart";

type CartDrawerProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCloseAutoFocus: ComponentProps<typeof SheetContent>["onCloseAutoFocus"];
};

export function CartDrawer({ open, onOpenChange, onCloseAutoFocus }: CartDrawerProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent onCloseAutoFocus={onCloseAutoFocus}>
        <DrawerCart onNavigate={() => onOpenChange(false)} />
        {/* Next to the drawer, and above its buttons where the screen is too narrow for both. */}
        <Toaster
          id={CART_TOASTER}
          containerAriaLabel="Cart messages"
          position="bottom-left"
          offset={{ bottom: "12rem" }}
          mobileOffset={{ bottom: "12rem" }}
        />
      </SheetContent>
    </Sheet>
  );
}

function DrawerCart({ onNavigate }: { onNavigate: () => void }) {
  const { cart, isFetching, refetch } = useCart();
  const { setQuantity, remove } = useCartActions();
  const messages = useCartMessages();

  let content;
  if (!cart) {
    content = isFetching ? (
      <CartLinesSkeleton />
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
          <SheetClose asChild>
            <Button variant="outline">Keep shopping</Button>
          </SheetClose>
        }
      />
    );
  } else {
    content = (
      <CartLines cart={cart}>
        {(item) => (
          <CartLine
            key={item.product_id}
            item={item}
            message={messages[item.product_id]}
            onQuantity={(quantity) => setQuantity(item, quantity)}
            onRemove={() => remove(item)}
            onNavigate={onNavigate}
          />
        )}
      </CartLines>
    );
  }

  return (
    <>
      <SheetHeader>
        <SheetTitle>Your cart</SheetTitle>
        <SheetDescription>
          {cart ? formatUnits(countUnits(cart.items)) : "Loading"}
        </SheetDescription>
      </SheetHeader>
      <SheetBody>{content}</SheetBody>
      {cart && cart.items.length > 0 && (
        <SheetFooter>
          <div className="flex items-baseline justify-between gap-4 pb-2">
            <span className="text-sm font-medium">Subtotal</span>
            <Price amount={cart.subtotal} />
          </div>
          <Button asChild size="lg">
            <Link href="/checkout" onClick={onNavigate}>
              Checkout
            </Link>
          </Button>
          <Button asChild variant="ghost">
            <Link href="/cart" onClick={onNavigate}>
              View cart
            </Link>
          </Button>
        </SheetFooter>
      )}
    </>
  );
}
