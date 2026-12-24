// Catalog data for Server Components.

import { cacheLife } from "next/cache";
import { cache } from "react";

import { ApiError, commerceApi, unwrap } from "@/lib/api/client";
import { findCategoryPath, listedCategories, parseCategoryId } from "@/lib/categories";
import { CATEGORY_CACHE_SECONDS, fetchCategories } from "@/lib/catalog-queries";

const CATEGORY_LIFE = {
  stale: CATEGORY_CACHE_SECONDS,
  revalidate: CATEGORY_CACHE_SECONDS,
  expire: 3600,
};
const TILES = 8;

/** The two top levels, for the menu. */
export async function getMenuCategories() {
  "use cache";
  cacheLife(CATEGORY_LIFE);
  return fetchCategories();
}

async function getAllCategories() {
  "use cache";
  cacheLife(CATEGORY_LIFE);
  const query = { depth: 0 };
  return (await unwrap(commerceApi.GET("/categories", { params: { query } }))).items;
}

/** The category of a URL segment like "85-fasteners", after everything above it. */
export const getCategoryPath = cache(async (segment: string) => {
  const id = parseCategoryId(segment);
  return id === null ? null : findCategoryPath(await getAllCategories(), id);
});

/**
 * The biggest categories, each with the photo of its most popular product. They come from the
 * second level, because one top category holds nearly the whole catalog.
 */
export async function getCategoryTiles() {
  "use cache";
  cacheLife(CATEGORY_LIFE);
  const second = (await fetchCategories()).flatMap((category) => category.children);
  return Promise.all(
    listedCategories(second)
      .slice(0, TILES)
      .map(async ({ id, name, product_count }) => {
        const query = { category_id: id, limit: 1 };
        const { items } = await unwrap(commerceApi.GET("/products", { params: { query } }));
        return { id, name, product_count, image_url: items[0]?.image_url ?? null };
      }),
  );
}

export async function getTopRated(limit: number) {
  const query = { sort: "rating" as const, limit };
  return (await unwrap(commerceApi.GET("/products", { params: { query } }))).items;
}

/** Null when the product does not exist. The page and its metadata share one request. */
export const getProduct = cache(async (id: string) => {
  try {
    return await unwrap(
      commerceApi.GET("/products/{product_id}", { params: { path: { product_id: id } } }),
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});
