import { readFileSync } from "node:fs";

import { expect, test } from "vitest";

import {
  categoryHref,
  type CategoryNode,
  findCategoryPath,
  HIDDEN_NAMES,
  listedCategories,
  MIN_PRODUCTS,
  parseCategoryId,
  slugify,
  withQuery,
} from "@/lib/categories";

function node(id: number, product_count: number, children: CategoryNode[] = []): CategoryNode {
  return { id, name: `C${id}`, product_count, has_children: children.length > 0, children };
}

test.each([
  ["Tapes, Adhesives & Sealants", "tapes-adhesives-sealants"],
  ["  Café & Bar ", "cafe-bar"],
  ["3D Printers", "3d-printers"],
  ["&", ""],
])("the slug of %s is '%s'", (name, slug) => {
  expect(slugify(name)).toBe(slug);
});

test("the address of a category has its id and slug, or only the id", () => {
  expect(categoryHref({ id: 85, name: "Fasteners" })).toBe("/c/85-fasteners");
  expect(categoryHref({ id: 7, name: "&" })).toBe("/c/7");
});

test.each([
  ["85-fasteners", 85],
  ["85", 85],
  ["85-", 85],
  ["85fasteners", null],
  ["fasteners", null],
  ["-85", null],
])("the id in %s is %s", (segment, id) => {
  expect(parseCategoryId(segment)).toBe(id);
});

test("the path of a category starts at the top", () => {
  const tree = [node(1, 1), node(2, 9, [node(3, 4), node(4, 5, [node(5, 5)])])];

  expect(findCategoryPath(tree, 5)?.map(({ id }) => id)).toEqual([2, 4, 5]);
  expect(findCategoryPath(tree, 6)).toBeNull();
});

test("the biggest categories come first, without those under 20 products", () => {
  const categories = [node(1, 20), node(2, 19), node(3, 80), node(4, 0)];

  expect(listedCategories(categories).map(({ id }) => id)).toEqual([3, 1]);
  expect(categories.map(({ id }) => id)).toEqual([1, 2, 3, 4]);
});

test("junk categories are not listed, but their address still finds them", () => {
  const junk = ["Persona Template", "B2B"].map((name, id) => ({ ...node(id, 90), name }));
  const similar = { ...node(9, 90), name: "B2B Supplies" };
  const categories = [...junk, similar];

  expect(listedCategories(categories)).toEqual([similar]);
  for (const category of junk) {
    expect(findCategoryPath(categories, category.id)).toEqual([category]);
  }
});

test("the rule for listed categories is the one that autocomplete uses", () => {
  const rule = readFileSync(
    new URL("../../../shared/src/cartwise_shared/categories.py", import.meta.url),
    "utf8",
  );
  const names = /^HIDDEN_CATEGORY_NAMES = \((.*)\)$/m.exec(rule)?.[1] ?? "";

  expect(/^MIN_LISTED_PRODUCTS = (\d+)$/m.exec(rule)?.[1]).toBe(String(MIN_PRODUCTS));
  expect([...names.matchAll(/"([^"]+)"/g)].map((match) => match[1])).toEqual([...HIDDEN_NAMES]);
});

test("a redirect keeps the query", () => {
  expect(withQuery("/c/85-fasteners", {})).toBe("/c/85-fasteners");
  expect(withQuery("/c/85-fasteners", { sort: "rating", q: ["a b", "&"], none: undefined })).toBe(
    "/c/85-fasteners?sort=rating&q=a+b&q=%26",
  );
});
