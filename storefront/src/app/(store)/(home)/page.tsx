import { connection } from "next/server";
import { Suspense } from "react";

import { AddToCartButton } from "@/components/add-to-cart-button";
import { CategoryTile } from "@/components/category-tile";
import { EmptyState } from "@/components/empty-state";
import { ProductCard } from "@/components/product-card";
import { getCategoryTiles, getTopRated } from "@/lib/catalog";
import { categoryHref } from "@/lib/categories";

import {
  HomeView,
  RAIL,
  RAIL_ITEM,
  RAIL_LENGTH,
  RailSkeleton,
  TILE_GRID,
  TilesSkeleton,
} from "./home-view";

function NothingYet() {
  return (
    <EmptyState title="The shelves are empty" description="Products appear here once the catalog is loaded." />
  );
}

async function Tiles() {
  await connection();
  const tiles = await getCategoryTiles();
  if (tiles.length === 0) return <NothingYet />;
  return (
    <ul className={TILE_GRID}>
      {tiles.map((tile) => (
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
  );
}

async function TopRated() {
  await connection();
  const products = await getTopRated(RAIL_LENGTH);
  if (products.length === 0) return <NothingYet />;
  return (
    <ul className={RAIL}>
      {products.map((product) => (
        <li key={product.id} className={RAIL_ITEM}>
          <ProductCard
            product={product}
            href={`/p/${product.id}`}
            action={<AddToCartButton product={product} />}
          />
        </li>
      ))}
    </ul>
  );
}

export default function Home() {
  return (
    <HomeView
      tiles={
        <Suspense fallback={<TilesSkeleton />}>
          <Tiles />
        </Suspense>
      }
      topRated={
        <Suspense fallback={<RailSkeleton />}>
          <TopRated />
        </Suspense>
      }
    />
  );
}
