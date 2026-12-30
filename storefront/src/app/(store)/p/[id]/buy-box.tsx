"use client";

import { ShoppingCartIcon } from "lucide-react";
import { useState } from "react";

import { useCartActions } from "@/components/cart-context";
import { QuantityStepper } from "@/components/quantity-stepper";
import { Button } from "@/components/ui/button";
import type { CartProduct } from "@/lib/cart";

export function BuyBox({ product, soldOut }: { product: CartProduct; soldOut: boolean }) {
  const { add } = useCartActions();
  const [quantity, setQuantity] = useState(1);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-4">
        <QuantityStepper value={quantity} onValueChange={setQuantity} disabled={soldOut} />
        <Button
          size="lg"
          disabled={soldOut}
          aria-describedby={soldOut ? "buy-note" : undefined}
          onClick={() => {
            add(product, quantity);
            setQuantity(1);
          }}
          className="flex-1 sm:max-w-xs"
        >
          <ShoppingCartIcon aria-hidden />
          Add to cart
        </Button>
      </div>
      {soldOut && (
        <p id="buy-note" className="text-sm text-muted-foreground">
          You can&apos;t add this product now, because it is sold out.
        </p>
      )}
    </div>
  );
}
