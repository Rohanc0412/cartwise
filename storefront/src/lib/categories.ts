import type { components } from "@/lib/api/commerce-api";

export type CategoryNode = components["schemas"]["CategoryNode"];
type CategoryRef = components["schemas"]["CategoryRef"];

/** The readable part of a URL: "Tapes, Adhesives & Sealants" becomes "tapes-adhesives-sealants". */
export function slugify(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

/** The only correct address of a category; a name without letters or digits leaves just the id. */
export function categoryHref({ id, name }: CategoryRef): string {
  const slug = slugify(name);
  return slug ? `/c/${id}-${slug}` : `/c/${id}`;
}

/** The address with the query of a request, for redirects. */
export function withQuery(
  href: string,
  query: Record<string, string | string[] | undefined>,
): string {
  const pairs = Object.entries(query).flatMap(([name, value]) =>
    [value ?? []].flat().map((single) => [name, single]),
  );
  return pairs.length > 0 ? `${href}?${new URLSearchParams(pairs)}` : href;
}

/** The id in "85-fasteners", or null when the text does not start with one. */
export function parseCategoryId(segment: string): number | null {
  const digits = /^(\d+)(?:-|$)/.exec(segment)?.[1];
  return digits === undefined ? null : Number(digits);
}

/** The category and everything above it, top category first; null when the id is not in the tree. */
export function findCategoryPath(tree: CategoryNode[], id: number): CategoryNode[] | null {
  for (const node of tree) {
    if (node.id === id) return [node];
    const below = findCategoryPath(node.children, id);
    if (below) return [node, ...below];
  }
  return null;
}

/**
 * The rule for listed categories is in shared/src/cartwise_shared/categories.py, which autocomplete
 * uses too. Change it there first; a test compares these values with it.
 */
export const MIN_PRODUCTS = 20;
export const HIDDEN_NAMES = new Set(["Persona Template", "B2B"]);

/**
 * The categories for the menu and the home page, the biggest first. Tiny and junk ones are left
 * out; their own pages still open.
 */
export function listedCategories(categories: CategoryNode[]): CategoryNode[] {
  return categories
    .filter(({ name, product_count }) => product_count >= MIN_PRODUCTS && !HIDDEN_NAMES.has(name))
    .sort((a, b) => b.product_count - a.product_count);
}
