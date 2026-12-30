"use client";

import { ShoppingCartIcon } from "lucide-react";

import { useCartActions } from "@/components/cart-context";
import { Button } from "@/components/ui/button";
import type { CartProduct } from "@/lib/cart";

type CardCartButtonProps = { title: string; onClick: () => void };

/** The small button on the photo of a product card. */
export function CardCartButton({ title, onClick }: CardCartButtonProps) {
  return (
    <Button
      variant="outline"
      size="icon"
      className="bg-card"
      aria-label={`Add to cart: ${title}`}
      onClick={onClick}
    >
      <ShoppingCartIcon aria-hidden />
    </Button>
  );
}

/** Puts one unit into the cart; the `action` of a ProductCard. */
export function AddToCartButton({ product }: { product: CartProduct }) {
  const { add } = useCartActions();
  const { id, title, price, image_url } = product;
  return (
    <CardCartButton title={title} onClick={() => add({ id, title, price, image_url }, 1)} />
  );
}
