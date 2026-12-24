"use client";

import { ShoppingCartIcon } from "lucide-react";
import { useState } from "react";

import { QuantityStepper } from "@/components/quantity-stepper";
import { Button } from "@/components/ui/button";

export function BuyBox({ soldOut }: { soldOut: boolean }) {
  const [quantity, setQuantity] = useState(1);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-4">
        <QuantityStepper value={quantity} onValueChange={setQuantity} disabled={soldOut} />
        {/* Step W3.7 connects it to the cart. */}
        <Button size="lg" disabled aria-describedby="buy-note" className="flex-1 sm:max-w-xs">
          <ShoppingCartIcon aria-hidden />
          Add to cart
        </Button>
      </div>
      <p id="buy-note" className="text-sm text-muted-foreground">
        {soldOut ? "This product is sold out." : "The cart is not open yet."}
      </p>
    </div>
  );
}
