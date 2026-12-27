// Requests of the search that run on the server and in the browser.

import { queryOptions } from "@tanstack/react-query";

import { commerceApi, searchApi, unwrap } from "@/lib/api/client";
import type { components } from "@/lib/api/search-api";
import { DEFAULT_MODE, DEFAULT_SORT, resultsKey, type SearchState } from "@/lib/search-params";

export type SearchResults = components["schemas"]["SearchResults"];
export type SearchItem = components["schemas"]["SearchItem"];
export type Facets = components["schemas"]["Facets"];
export type Suggestion = components["schemas"]["Suggestion"];

/** Fills the last row of the grid with 2, 3 and 4 columns, so every page starts a new row. */
export const RESULTS_PER_PAGE = 24;
/** What autocomplete accepts. */
export const MIN_SUGGEST_LENGTH = 2;
const MAX_SUGGEST_LENGTH = 100;

/** One page of results; `state.q` must not be empty. */
export function resultsQuery(state: SearchState, page: number) {
  const query = {
    q: state.q,
    limit: RESULTS_PER_PAGE,
    offset: (page - 1) * RESULTS_PER_PAGE,
    ...(state.mode !== DEFAULT_MODE && { mode: state.mode }),
    ...(state.sort !== DEFAULT_SORT && { sort: state.sort }),
    ...(state.category !== null && { category_id: state.category }),
    ...(state.brand !== null && { brand_id: state.brand }),
    ...(state.minPrice !== null && { min_price: state.minPrice }),
    ...(state.maxPrice !== null && { max_price: state.maxPrice }),
    ...(state.rating !== null && { min_rating: state.rating }),
  };
  return queryOptions({
    queryKey: ["search", resultsKey(state), page],
    queryFn: ({ signal }) => unwrap(searchApi.GET("/search", { params: { query }, signal })),
  });
}

export function suggestionsQuery(text: string) {
  const q = text.trim().toLowerCase().slice(0, MAX_SUGGEST_LENGTH);
  return queryOptions({
    queryKey: ["suggestions", q],
    queryFn: ({ signal }) =>
      unwrap(searchApi.GET("/autocomplete", { params: { query: { q } }, signal })),
    enabled: q.length >= MIN_SUGGEST_LENGTH,
  });
}

// The facets name only the 20 biggest values, so a filter from a link may have an unknown name.
// No endpoint names a single brand or category, but every product does. Null when none has it.

export function brandNameQuery(id: number | null) {
  return queryOptions({
    queryKey: ["brand-name", id],
    queryFn: async ({ signal }) => {
      const query = { brand_id: id, limit: 1 };
      const page = await unwrap(commerceApi.GET("/products", { params: { query }, signal }));
      return page.items[0]?.brand?.name ?? null;
    },
    enabled: id !== null,
  });
}

export function categoryNameQuery(id: number | null) {
  return queryOptions({
    queryKey: ["category-name", id],
    queryFn: async ({ signal }) => {
      const query = { category_id: id, limit: 1 };
      const page = await unwrap(commerceApi.GET("/products", { params: { query }, signal }));
      if (page.items.length === 0) return null;
      const path = { product_id: page.items[0].id };
      const product = await unwrap(
        commerceApi.GET("/products/{product_id}", { params: { path }, signal }),
      );
      return product.category_path.find((category) => category.id === id)?.name ?? null;
    },
    enabled: id !== null,
  });
}
