import type { ReactNode } from "react";

import { ProductCardSkeleton } from "@/components/product-card";

/** The cards of a category; each child is one <li>. */
export function ProductGrid({ children }: { children: ReactNode }) {
  return (
    <ul className="grid grid-cols-2 gap-x-4 gap-y-10 md:grid-cols-3 md:gap-x-6 lg:grid-cols-4">
      {children}
    </ul>
  );
}

export function ProductGridSkeleton() {
  return (
    <ProductGrid>
      {Array.from({ length: 12 }, (_, index) => (
        <li key={index}>
          <ProductCardSkeleton />
        </li>
      ))}
    </ProductGrid>
  );
}
