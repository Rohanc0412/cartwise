import Link from "next/link";
import type { ReactNode } from "react";

import { CategoryTileSkeleton } from "@/components/category-tile";
import { ProductCardSkeleton } from "@/components/product-card";
import { Button } from "@/components/ui/button";

export const RAIL_LENGTH = 5;

/** Hero, tiles and rail; loading.tsx shows it with skeletons in place of the data. */
export function HomeView({ tiles, topRated }: { tiles: ReactNode; topRated: ReactNode }) {
  return (
    <div className="flex flex-col gap-12 lg:gap-16">
      <section className="flex flex-col items-start gap-5 pt-4 sm:pt-8 lg:pt-10">
        <h1 className="max-w-4xl text-4xl leading-tight font-medium sm:text-5xl">
          Supplies for the bench, the lab and the shop floor
        </h1>
        <p className="max-w-prose text-muted-foreground">
          Compare prices, ratings and real reviews, from single fasteners to test equipment.
        </p>
        <Button asChild size="lg">
          <Link href="#categories">Browse categories</Link>
        </Button>
      </section>

      <section
        id="categories"
        aria-labelledby="categories-title"
        className="flex scroll-mt-6 flex-col gap-6"
      >
        <h2 id="categories-title" className="text-2xl font-semibold">
          Shop by category
        </h2>
        {tiles}
      </section>

      <section aria-labelledby="top-rated-title" className="flex flex-col gap-6">
        <h2 id="top-rated-title" className="text-2xl font-semibold">
          Top rated
        </h2>
        {topRated}
      </section>
    </div>
  );
}

export const TILE_GRID = "grid grid-cols-2 gap-x-4 gap-y-8 md:gap-x-6 lg:grid-cols-4";
// A row that scrolls sideways until all cards fit. The padding keeps focus outlines visible.
export const RAIL =
  "-mx-4 flex snap-x scroll-px-4 gap-4 overflow-x-auto px-4 py-2 sm:-mx-6 sm:scroll-px-6 sm:px-6 md:gap-6 lg:mx-0 lg:grid lg:grid-cols-5 lg:overflow-visible lg:px-0";
export const RAIL_ITEM = "w-44 shrink-0 snap-start sm:w-52 lg:w-auto";

export function TilesSkeleton() {
  return (
    <div className={TILE_GRID}>
      {Array.from({ length: 8 }, (_, index) => (
        <CategoryTileSkeleton key={index} />
      ))}
    </div>
  );
}

export function RailSkeleton() {
  return (
    <div className={RAIL}>
      {Array.from({ length: RAIL_LENGTH }, (_, index) => (
        <div key={index} className={RAIL_ITEM}>
          <ProductCardSkeleton />
        </div>
      ))}
    </div>
  );
}
