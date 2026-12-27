import { dehydrate, HydrationBoundary, QueryClient } from "@tanstack/react-query";
import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { CategoryTile, CategoryTileSkeleton } from "@/components/category-tile";
import { getCategoryTiles } from "@/lib/catalog";
import { categoryHref } from "@/lib/categories";
import { parseSearch } from "@/lib/search-params";
import { brandNameQuery, categoryNameQuery, resultsQuery } from "@/lib/search-queries";

import { SearchSkeleton } from "./search-skeleton";
import { SearchView } from "./search-view";

export const metadata: Metadata = {
  title: "Search",
  // Endless combinations of words and filters are no pages for a search engine.
  robots: { index: false },
};

const TILES = 4;
const TILE_GRID = "grid grid-cols-2 gap-x-4 gap-y-8 md:gap-x-6 lg:grid-cols-4";

export default function SearchPage({ searchParams }: PageProps<"/search">) {
  return (
    <Suspense fallback={<SearchSkeleton />}>
      <Search searchParams={searchParams} />
    </Suspense>
  );
}

/** Loads what the URL asks for; after that, the browser follows the URL by itself. */
async function Search({ searchParams }: Pick<PageProps<"/search">, "searchParams">) {
  const params = Object.entries(await searchParams).flatMap(([name, value]) =>
    // Of a repeated name, the first counts, as in URLSearchParams.get.
    value === undefined ? [] : [[name, [value].flat()[0]]],
  );
  const state = parseSearch(new URLSearchParams(params));
  const client = new QueryClient();
  if (state.q) {
    const page = resultsQuery(state, state.page);
    // Nothing here throws: what fails is missing, and the browser then tries it itself.
    await client.prefetchQuery(page);
    const facets = client.getQueryData(page.queryKey)?.facets;
    await Promise.all([
      state.brand !== null &&
        !facets?.brands.some(({ id }) => id === state.brand) &&
        client.prefetchQuery(brandNameQuery(state.brand)),
      state.category !== null &&
        !facets?.categories.some(({ id }) => id === state.category) &&
        client.prefetchQuery(categoryNameQuery(state.category)),
    ]);
  }
  return (
    <HydrationBoundary state={dehydrate(client)}>
      <SearchView
        popular={
          <Suspense fallback={<PopularSkeleton />}>
            <PopularCategories />
          </Suspense>
        }
      />
    </HydrationBoundary>
  );
}

function PopularSkeleton() {
  return (
    <div className={TILE_GRID}>
      {Array.from({ length: TILES }, (_, index) => (
        <CategoryTileSkeleton key={index} />
      ))}
    </div>
  );
}

/** For a search without results or without a text. */
async function PopularCategories() {
  await connection();
  const tiles = await getCategoryTiles().catch(() => []);
  if (tiles.length === 0) return null;
  return (
    <section aria-labelledby="popular-title" className="flex flex-col gap-6">
      <h2 id="popular-title" className="text-2xl font-semibold">
        Popular categories
      </h2>
      <ul className={TILE_GRID}>
        {tiles.slice(0, TILES).map((tile) => (
          <li key={tile.id}>
            <CategoryTile
              name={tile.name}
              productCount={tile.product_count}
              href={categoryHref(tile)}
              imageUrl={tile.image_url}
            />
          </li>
        ))}
      </ul>
    </section>
  );
}
