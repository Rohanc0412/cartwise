// Requests of the catalog that run on the server and in the browser.

import { commerceApi, unwrap } from "@/lib/api/client";
import type { components, operations } from "@/lib/api/commerce-api";

export type ProductPage = components["schemas"]["ProductPage"];
export type ReviewPage = components["schemas"]["ReviewPage"];
type ProductQuery = NonNullable<operations["list_products_products_get"]["parameters"]["query"]>;
type ReviewQuery = NonNullable<
  operations["list_reviews_products__product_id__reviews_get"]["parameters"]["query"]
>;
export type ProductSort = NonNullable<ProductQuery["sort"]>;
export type ReviewSort = NonNullable<ReviewQuery["sort"]>;

export const CATEGORY_CACHE_SECONDS = 300;

/** Fills the last row of the grid with 2, 3 and 4 columns. */
const PRODUCTS_PER_PAGE = 24;
const REVIEWS_PER_PAGE = 10;

export const PRODUCT_SORTS: Record<ProductSort, string> = {
  popularity: "Most popular",
  price_asc: "Price, low to high",
  price_desc: "Price, high to low",
  rating: "Highest rated",
};

export const REVIEW_SORTS: Record<ReviewSort, string> = {
  most_helpful: "Most helpful",
  newest: "Newest",
  highest: "Highest rated",
  lowest: "Lowest rated",
};
export const DEFAULT_REVIEW_SORT: ReviewSort = "most_helpful";

/** The sort in the URL; anything unknown means the default. */
export function parseProductSort(value: string | string[] | undefined): ProductSort {
  return typeof value === "string" && Object.hasOwn(PRODUCT_SORTS, value)
    ? (value as ProductSort)
    : "popularity";
}

/** With a parent: the level below it. Without: the two top levels. */
export async function fetchCategories(parentId?: number, signal?: AbortSignal) {
  const query = parentId === undefined ? {} : { parent_id: parentId, depth: 1 };
  return (await unwrap(commerceApi.GET("/categories", { params: { query }, signal }))).items;
}

export function fetchProducts(
  filter: { categoryId: number; sort: ProductSort },
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<ProductPage> {
  const query = {
    category_id: filter.categoryId,
    sort: filter.sort,
    limit: PRODUCTS_PER_PAGE,
    ...(cursor ? { cursor } : {}),
  };
  return unwrap(commerceApi.GET("/products", { params: { query }, signal }));
}

export function fetchReviews(
  filter: { productId: string; sort: ReviewSort; rating: number | null },
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<ReviewPage> {
  const query = {
    sort: filter.sort,
    limit: REVIEWS_PER_PAGE,
    ...(filter.rating ? { rating: filter.rating } : {}),
    ...(cursor ? { cursor } : {}),
  };
  const path = { product_id: filter.productId };
  return unwrap(
    commerceApi.GET("/products/{product_id}/reviews", { params: { path, query }, signal }),
  );
}
