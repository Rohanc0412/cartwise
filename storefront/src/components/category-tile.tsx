import Link from "next/link";

import { ProductPhoto } from "@/components/product-photo";
import { Skeleton } from "@/components/ui/skeleton";

const count = new Intl.NumberFormat("en-US");

type CategoryTileProps = {
  name: string;
  productCount: number;
  href: string;
  /** The photo of a product in the category. */
  imageUrl: string | null;
};

export function CategoryTile({ name, productCount, href, imageUrl }: CategoryTileProps) {
  return (
    <div className="relative flex flex-col gap-3">
      <div className="relative aspect-category overflow-hidden rounded-md bg-mat">
        {/* The name next to it says it all, so screen readers skip the photo. */}
        <ProductPhoto src={imageUrl} alt="" />
      </div>
      <div className="flex flex-col gap-1">
        <h3 className="leading-5 font-medium">
          <Link
            href={href}
            className="underline-offset-4 outline-none after:absolute after:inset-0 after:rounded-md hover:underline focus-visible:after:outline-2 focus-visible:after:outline-offset-4 focus-visible:after:outline-ring"
          >
            {name}
          </Link>
        </h3>
        <p className="text-sm text-muted-foreground tabular-nums">
          {count.format(productCount)} {productCount === 1 ? "product" : "products"}
        </p>
      </div>
    </div>
  );
}

export function CategoryTileSkeleton() {
  return (
    <div aria-hidden className="flex flex-col gap-3">
      <Skeleton className="aspect-category w-full rounded-md" />
      <div className="flex flex-col gap-1">
        <Skeleton variant="text" className="w-3/4" />
        <Skeleton variant="text" className="w-1/3" />
      </div>
    </div>
  );
}
