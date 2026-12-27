import { describe, expect, test } from "vitest";

import {
  hasFilters,
  parseSearch,
  priceLabel,
  resultsKey,
  searchHref,
  type SearchState,
  totalLabel,
} from "./search-params";

const parse = (query: string) => parseSearch(new URLSearchParams(query));

const EVERYTHING: SearchState = {
  q: "drill bits",
  brand: 583,
  category: 60,
  minPrice: "25.00",
  maxPrice: "49.99",
  rating: 4,
  sort: "price_asc",
  mode: "keyword",
  page: 3,
};

describe("the URL of a search", () => {
  test("keeps the whole state", () => {
    const href = searchHref(EVERYTHING);

    expect(href).toBe(
      "/search?q=drill+bits&brand=583&category=60&min_price=25.00&max_price=49.99&rating=4&sort=price_asc&mode=keyword&page=3",
    );
    expect(parse(href.split("?")[1])).toEqual(EVERYTHING);
  });

  test("leaves out the defaults", () => {
    expect(searchHref(parse("q=tape&sort=relevance&mode=reranked&page=1"))).toBe("/search?q=tape");
    expect(searchHref(parse(""))).toBe("/search");
  });

  test("reads the brand links of autocomplete", () => {
    expect(parse("q=Drill+Hog&brand=40297")).toMatchObject({ q: "Drill Hog", brand: 40297 });
  });

  test.each([
    "category=0",
    "category=2147483648",
    "brand=abc",
    "brand=-1",
    "min_price=1e3",
    "max_price=9.999",
    "rating=6",
    "sort=toString",
    "mode=magic",
    "page=0",
  ])("ignores %s, which the API would refuse", (query) => {
    expect(parse(`q=tape&${query}`)).toEqual(parse("q=tape"));
  });

  test("cleans the text", () => {
    expect(parse("q=++tape%00+").q).toBe("tape");
    expect(parse(`q=${"a".repeat(600)}`).q).toHaveLength(500);
  });
});

test("the place in the results does not change which results they are", () => {
  expect(resultsKey({ ...EVERYTHING, page: 9 })).toBe(resultsKey(EVERYTHING));
  expect(resultsKey({ ...EVERYTHING, sort: "rating" })).not.toBe(resultsKey(EVERYTHING));
});

test("only filters count as filters", () => {
  expect(hasFilters(parse("q=tape&sort=rating&mode=keyword&page=2"))).toBe(false);
  expect(hasFilters(parse("q=tape&max_price=5"))).toBe(true);
});

test.each([
  [null, "24.99", "Under $25"],
  [null, "30", "Up to $30"],
  ["25.00", "49.99", "$25 to $49.99"],
  ["200.00", null, "$200 and up"],
])("the price range %s to %s", (min_price, max_price, label) => {
  expect(priceLabel({ min_price, max_price })).toBe(label);
});

test.each([
  [1000, "reranked", "1,000+ results"],
  [1000, "hybrid", "1,000+ results"],
  [999, "reranked", "999 results"],
  [500, "keyword", "500+ results"],
  [500, "semantic", "500+ results"],
  [500, "reranked", "500 results"],
  [1, "keyword", "1 result"],
  [0, "keyword", "0 results"],
] as const)("a total of %i in the mode %s", (total, mode, label) => {
  expect(totalLabel(total, mode)).toBe(label);
});
