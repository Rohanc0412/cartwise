"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { PackageOpenIcon } from "lucide-react";

import { AddToCartButton } from "@/components/add-to-cart-button";
import { EmptyState } from "@/components/empty-state";
import { LoadMore } from "@/components/load-more";
import { ProductCard } from "@/components/product-card";
import { fetchProducts, type ProductPage, type ProductSort } from "@/lib/catalog-queries";

import { ProductGrid } from "./product-grid";

type ProductListProps = {
  categoryId: number;
  sort: ProductSort;
  /** Rendered by the server. */
  firstPage: ProductPage;
  total: number;
};

export function ProductList({ categoryId, sort, firstPage, total }: ProductListProps) {
  const query = useInfiniteQuery({
    queryKey: ["products", categoryId, sort],
    queryFn: ({ pageParam, signal }) => fetchProducts({ categoryId, sort }, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    initialData: { pages: [firstPage], pageParams: [null] },
  });
  const products = query.data.pages.flatMap((page) => page.items);

  if (products.length === 0) {
    return (
      <EmptyState
        icon={PackageOpenIcon}
        title="Nothing here yet"
        description="This category has no products. The menu at the top lists the others."
      />
    );
  }
  return (
    <div className="flex flex-col gap-10">
      <ProductGrid>
        {products.map((product, index) => (
          <li key={product.id}>
            <ProductCard
              product={product}
              href={`/p/${product.id}`}
              preload={index < 4}
              action={<AddToCartButton product={product} />}
            />
          </li>
        ))}
      </ProductGrid>
      <LoadMore query={query} shown={products.length} total={total} noun="products" />
    </div>
  );
}
