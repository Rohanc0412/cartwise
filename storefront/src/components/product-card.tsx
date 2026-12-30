import Link from "next/link";
import type { ReactNode } from "react";

import { HighlightedText } from "@/components/highlighted-text";
import { Price } from "@/components/price";
import { ProductPhoto } from "@/components/product-photo";
import { RatingStars } from "@/components/rating-stars";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import type { components } from "@/lib/api/commerce-api";
import { cn } from "@/lib/utils";

type ProductSummary = components["schemas"]["ProductSummary"];

type ProductCardProps = {
  /** Search results have no brand. */
  product: Omit<ProductSummary, "brand"> & Partial<Pick<ProductSummary, "brand">>;
  href: string;
  /** The price before a sale, in US dollars. */
  compareAt?: string;
  /** For a card that is visible when the page opens: load its photo first. */
  preload?: boolean;
  /** What the shopper searched for; its words are marked in the title. */
  query?: string;
  /** A small button on the photo, such as AddToCartButton. */
  action?: ReactNode;
  /** Holds the card in a state; only for /design. */
  "data-show"?: "hover" | "focus";
};

export function ProductCard({
  product,
  href,
  compareAt,
  preload,
  query,
  action,
  "data-show": show,
}: ProductCardProps) {
  const saving = compareAt ? Math.round((1 - Number(product.price) / Number(compareAt)) * 100) : 0;

  return (
    <article className="relative flex flex-col gap-3">
      <div className="relative aspect-product overflow-hidden rounded-md bg-mat">
        <ProductPhoto src={product.image_url} alt={product.title} preload={preload} />
        {saving > 0 && (
          <Badge variant="sale" className="absolute top-2 left-2">
            {saving}% off
          </Badge>
        )}
      </div>
      {/* The price is first, so prices line up in a row however long the titles are. */}
      <Price amount={product.price} compareAt={compareAt} />
      <div className="flex flex-col gap-1">
        {/* Without a brand below it, a short title keeps the space of two lines: the ratings line up,
            and all cards of the virtual list of the search are equally high. */}
        <h3 className={cn("text-sm leading-5 font-medium", !product.brand && "min-h-10")}>
          {/* The link covers the whole card. */}
          <Link
            href={href}
            data-show={show}
            className="line-clamp-2 underline-offset-4 outline-none after:absolute after:inset-0 after:rounded-md hover:underline focus-visible:after:outline-2 focus-visible:after:outline-offset-4 focus-visible:after:outline-ring"
          >
            {query ? <HighlightedText text={product.title} query={query} /> : product.title}
          </Link>
        </h3>
        {product.brand && (
          <p className="truncate text-sm text-muted-foreground">{product.brand.name}</p>
        )}
      </div>
      <RatingStars value={product.average_rating} count={product.rating_count} />
      {/* Last, so that people hear what the product is before the button. The rest of this layer
          lets clicks through to the link. */}
      {action && (
        <div className="pointer-events-none absolute inset-x-0 top-0 z-10 flex aspect-product items-end justify-end p-2 *:pointer-events-auto">
          {action}
        </div>
      )}
    </article>
  );
}

/** Takes the same space as a ProductCard with a title of two lines, with or without a brand. */
export function ProductCardSkeleton({ brand = true }: { brand?: boolean }) {
  return (
    <div aria-hidden className="flex flex-col gap-3">
      <Skeleton variant="photo" />
      <Skeleton className="my-1 h-5 w-20" />
      <div className="flex flex-col gap-1">
        <div>
          <Skeleton variant="text" className="my-0 mt-1 mb-2" />
          <Skeleton variant="text" className="w-3/4" />
        </div>
        {brand && <Skeleton variant="text" className="w-1/3" />}
      </div>
      <Skeleton className="h-4 w-28" />
    </div>
  );
}
