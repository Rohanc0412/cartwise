// The state of the search page, which lives in its URL.

import type { components, operations } from "@/lib/api/search-api";

type SearchQuery = operations["search_search_get"]["parameters"]["query"];
export type SearchMode = NonNullable<SearchQuery["mode"]>;
export type SearchSort = NonNullable<SearchQuery["sort"]>;
export type PriceRange = Pick<components["schemas"]["PriceFacet"], "min_price" | "max_price">;

export type SearchFilters = {
  category: number | null;
  brand: number | null;
  minPrice: string | null;
  maxPrice: string | null;
  rating: number | null;
};

export type SearchState = SearchFilters & {
  q: string;
  /** The API's default mode has no place in the URL. */
  mode: SearchMode;
  sort: SearchSort;
  /** The page of results at the top of the screen, from 1. */
  page: number;
};

export const DEFAULT_MODE: SearchMode = "reranked";
export const DEFAULT_SORT: SearchSort = "relevance";

export const SEARCH_SORTS: Record<SearchSort, string> = {
  relevance: "Best match",
  price_asc: "Price, low to high",
  price_desc: "Price, high to low",
  rating: "Highest rated",
};

export const NO_FILTERS: SearchFilters = {
  category: null,
  brand: null,
  minPrice: null,
  maxPrice: null,
  rating: null,
};

const MODES: SearchMode[] = ["keyword", "semantic", "hybrid", "reranked"];
const MAX_QUERY_LENGTH = 500;
const MAX_ID = 2 ** 31 - 1;

function parseWhole(value: string | null, max = MAX_ID): number | null {
  if (value === null || !/^\d{1,10}$/.test(value)) return null;
  const number = Number(value);
  return number >= 1 && number <= max ? number : null;
}

function parsePrice(value: string | null): string | null {
  return value !== null && /^\d{1,8}(\.\d{1,2})?$/.test(value) ? value : null;
}

/** What a shopper typed, as the API accepts it. */
export function cleanQuery(text: string): string {
  return text.replaceAll("\0", "").trim().slice(0, MAX_QUERY_LENGTH).trim();
}

/** Reads the state from a URL. Anything the API would refuse counts as missing. */
export function parseSearch(params: Pick<URLSearchParams, "get">): SearchState {
  const mode = params.get("mode");
  const sort = params.get("sort");
  return {
    q: cleanQuery(params.get("q") ?? ""),
    category: parseWhole(params.get("category")),
    brand: parseWhole(params.get("brand")),
    minPrice: parsePrice(params.get("min_price")),
    maxPrice: parsePrice(params.get("max_price")),
    rating: parseWhole(params.get("rating"), 5),
    mode: MODES.find((known) => known === mode) ?? DEFAULT_MODE,
    sort: sort !== null && Object.hasOwn(SEARCH_SORTS, sort) ? (sort as SearchSort) : DEFAULT_SORT,
    page: parseWhole(params.get("page")) ?? 1,
  };
}

/** The address of a state, without what has its default value. */
export function searchHref(state: Partial<SearchState>): string {
  const { mode, sort, page } = state;
  // The names q and brand are also in the brand links of autocomplete, in search-api.
  const values = {
    q: state.q,
    brand: state.brand,
    category: state.category,
    min_price: state.minPrice,
    max_price: state.maxPrice,
    rating: state.rating,
    sort: sort === DEFAULT_SORT ? null : sort,
    mode: mode === DEFAULT_MODE ? null : mode,
    page: page === 1 ? null : page,
  };
  const pairs = Object.entries(values).flatMap(([name, value]) =>
    value === null || value === undefined || value === "" ? [] : [[name, String(value)]],
  );
  return pairs.length > 0 ? `/search?${new URLSearchParams(pairs)}` : "/search";
}

/** Two states with the same key have the same results; only the place in them can differ. */
export function resultsKey(state: SearchState): string {
  return searchHref({ ...state, page: 1 });
}

export function hasFilters(filters: SearchFilters): boolean {
  return (Object.keys(NO_FILTERS) as (keyof SearchFilters)[]).some((name) => filters[name] !== null);
}

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  trailingZeroDisplay: "stripIfInteger",
});

/** "Under $25", "$25 to $49.99" or "$200 and up". */
export function priceLabel({ min_price: min, max_price: max }: PriceRange): string {
  if (min === null && max === null) return "Any price";
  // A range that ends at 24.99 holds everything below 25.
  if (min === null) {
    const cents = Math.round(Number(max) * 100);
    return cents % 100 === 99
      ? `Under ${dollars.format((cents + 1) / 100)}`
      : `Up to ${dollars.format(Number(max))}`;
  }
  if (max === null) return `${dollars.format(Number(min))} and up`;
  return `${dollars.format(Number(min))} to ${dollars.format(Number(max))}`;
}

export const ratingLabel = (rating: number) => (rating === 5 ? "5 stars" : `${rating} stars and up`);

const count = new Intl.NumberFormat("en-US");

/** A search ranks a limited number of products, so a total at that limit means "or more". */
export function totalLabel(total: number, mode: SearchMode): string {
  const cap = mode === "keyword" || mode === "semantic" ? 500 : 1000;
  return `${count.format(total)}${total >= cap ? "+" : ""} ${total === 1 ? "result" : "results"}`;
}
