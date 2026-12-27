"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckIcon } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  priceLabel,
  ratingLabel,
  type SearchFilters,
  type SearchState,
} from "@/lib/search-params";
import { brandNameQuery, categoryNameQuery, type Facets } from "@/lib/search-queries";
import { cn } from "@/lib/utils";

const count = new Intl.NumberFormat("en-US");
const VISIBLE_VALUES = 8;
const INDENTS = ["", "pl-2", "pl-4", "pl-6", "pl-8", "pl-10"];

/** The names of the active category and brand, also when the facets do not list them. */
function useActiveNames(filters: SearchFilters, facets: Facets | null | undefined) {
  const listedCategory = facets?.categories.find(({ id }) => id === filters.category)?.name;
  const listedBrand = facets?.brands.find(({ id }) => id === filters.brand)?.name;
  // Asks only for a name that is not listed.
  const category = useQuery(categoryNameQuery(listedCategory ? null : filters.category));
  const brand = useQuery(brandNameQuery(listedBrand ? null : filters.brand));
  return {
    category: listedCategory ?? category.data ?? "Chosen category",
    brand: listedBrand ?? brand.data ?? "Chosen brand",
  };
}

const priceRange = (filters: SearchFilters) => ({
  min_price: filters.minPrice,
  max_price: filters.maxPrice,
});
const hasPrice = ({ minPrice, maxPrice }: SearchFilters) => minPrice !== null || maxPrice !== null;

export type ActiveFilter = { name: string; label: string; without: Partial<SearchState> };

/** The active filters for the chips, each with the change that removes it. */
export function useActiveFilters(
  state: SearchState,
  facets: Facets | null | undefined,
): ActiveFilter[] {
  const names = useActiveNames(state, facets);
  const active: ActiveFilter[] = [];
  if (state.category !== null) {
    active.push({ name: "category", label: names.category, without: { category: null } });
  }
  if (state.brand !== null) {
    active.push({ name: "brand", label: names.brand, without: { brand: null } });
  }
  if (hasPrice(state)) {
    active.push({
      name: "price",
      label: priceLabel(priceRange(state)),
      without: { minPrice: null, maxPrice: null },
    });
  }
  if (state.rating !== null) {
    active.push({ name: "rating", label: ratingLabel(state.rating), without: { rating: null } });
  }
  return active;
}

type Value = {
  key: string;
  label: string;
  /** Missing for an active value that the facets do not list. */
  count?: number;
  active: boolean;
  /** How deep a category is below the others in the list. */
  depth?: number;
  /** The filters after a click: a second click on an active value removes it. */
  patch: Partial<SearchFilters>;
};

function FilterValue({ value, onChoose }: { value: Value; onChoose: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={value.active}
      onClick={onChoose}
      className="flex min-h-9 w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm leading-5 transition-colors focus-ring hover:bg-accent aria-pressed:bg-accent aria-pressed:font-medium lg:min-h-8 lg:py-1"
    >
      <span className={cn("min-w-0 flex-1 wrap-anywhere", INDENTS[value.depth ?? 0])}>
        {value.label}
      </span>
      {value.active && <CheckIcon aria-hidden className="size-4 shrink-0 text-primary" />}
      {value.count !== undefined && (
        <span className="shrink-0 text-xs font-normal text-muted-foreground tabular-nums">
          {count.format(value.count)}
        </span>
      )}
    </button>
  );
}

type GroupProps = {
  title: string;
  /** What "Show all" lists: "categories". */
  noun: string;
  values: Value[];
  /** The values to show first, for a list whose first ones are not simply its start. */
  short?: Value[];
  onChange: (patch: Partial<SearchFilters>) => void;
};

function FilterGroup({
  title,
  noun,
  values: all,
  short,
  onChange,
}: GroupProps) {
  const id = useId();
  const [showAll, setShowAll] = useState(false);
  // A value without products leads nowhere, but an active one must stay removable.
  const values = all.filter(({ active, count: products }) => active || products !== 0);
  if (values.length === 0) return null;
  const long = values.length > VISIBLE_VALUES + 1;
  const visible = long && !showAll ? (short ?? values.slice(0, VISIBLE_VALUES)) : values;
  // An active value never hides behind the button.
  const hiddenActive = values.filter(
    ({ active, key }) => active && !visible.some((value) => value.key === key),
  );
  return (
    <div role="group" aria-labelledby={id} className="flex flex-col gap-2">
      <h3 id={id} className="px-2 text-sm font-semibold">
        {title}
      </h3>
      <ul>
        {[...visible, ...hiddenActive].map((value) => (
          <li key={value.key}>
            <FilterValue value={value} onChoose={() => onChange(value.patch)} />
          </li>
        ))}
      </ul>
      {long && (
        <Button
          variant="link"
          size="sm"
          className="self-start px-2"
          aria-expanded={showAll}
          onClick={() => setShowAll(!showAll)}
        >
          {showAll ? `Fewer ${noun}` : `All ${values.length} ${noun}`}
        </Button>
      )}
    </div>
  );
}

/** The categories as a tree; every parent of a listed category is in the list too. */
function categoryTree(categories: Facets["categories"], filters: SearchFilters): Value[] {
  const below = (parent: number | null, depth: number): Value[] =>
    categories
      .filter(({ parent_id }) => parent_id === parent)
      .flatMap(({ id, name, count: products }) => {
        const active = id === filters.category;
        const value: Value = {
          key: String(id),
          label: name,
          count: products,
          active,
          depth: Math.min(depth, INDENTS.length - 1),
          patch: { category: active ? null : id },
        };
        return [value, ...below(id, depth + 1)];
      });
  return below(null, 0);
}

function brandValues(facets: Facets | null, filters: SearchFilters, name: string): Value[] {
  const brands = facets?.brands ?? [];
  const values = brands.map(({ id, name: label, count: products }): Value => {
    const active = id === filters.brand;
    return {
      key: String(id),
      label,
      count: products,
      active,
      patch: { brand: active ? null : id },
    };
  });
  if (filters.brand !== null && !brands.some(({ id }) => id === filters.brand)) {
    values.unshift({
      key: String(filters.brand),
      label: name,
      active: true,
      patch: { brand: null },
    });
  }
  return values;
}

const samePrice = (a: string | null, b: string | null) =>
  a === null || b === null ? a === b : Number(a) === Number(b);

function priceValues(facets: Facets | null, filters: SearchFilters): Value[] {
  const none = { minPrice: null, maxPrice: null };
  const values = (facets?.prices ?? []).map((range): Value => {
    const active =
      hasPrice(filters) &&
      samePrice(range.min_price, filters.minPrice) &&
      samePrice(range.max_price, filters.maxPrice);
    return {
      key: priceLabel(range),
      label: priceLabel(range),
      count: range.count,
      active,
      patch: active ? none : { minPrice: range.min_price, maxPrice: range.max_price },
    };
  });
  // A link can have any range.
  if (hasPrice(filters) && !values.some(({ active }) => active)) {
    const label = priceLabel(priceRange(filters));
    values.unshift({ key: "chosen", label, active: true, patch: none });
  }
  return values;
}

function ratingValues(facets: Facets | null, filters: SearchFilters): Value[] {
  const ratings = facets?.ratings ?? [];
  const values = ratings.map(({ min_rating, count: products }): Value => {
    const active = min_rating === filters.rating;
    return {
      key: String(min_rating),
      label: ratingLabel(min_rating),
      count: products,
      active,
      patch: { rating: active ? null : min_rating },
    };
  });
  if (filters.rating !== null && !ratings.some((rating) => rating.min_rating === filters.rating)) {
    values.unshift({
      key: "chosen",
      label: ratingLabel(filters.rating),
      active: true,
      patch: { rating: null },
    });
  }
  return values;
}

type FiltersProps = {
  filters: SearchFilters;
  /** Null when counting took too long. */
  facets: Facets | null;
  onChange: (patch: Partial<SearchFilters>) => void;
};

/** Every filter with the number of products behind it. Each group has at most one active value. */
export function Filters({ filters, facets, onChange }: FiltersProps) {
  const categories = facets?.categories ?? [];
  const names = useActiveNames(filters, facets);
  // The facet has only the 20 biggest categories; the active one must stay visible and removable.
  const unlisted: Value[] =
    filters.category === null || categories.some(({ id }) => id === filters.category)
      ? []
      : [
          {
            key: String(filters.category),
            label: names.category,
            active: true,
            patch: { category: null },
          },
        ];
  return (
    <div className="flex flex-col gap-6">
      {!facets && (
        <p className="px-2 text-sm text-muted-foreground">
          The filters took too long to load. Change the search to try again.
        </p>
      )}
      <FilterGroup
        title="Category"
        noun="categories"
        values={[...unlisted, ...categoryTree(categories, filters)]}
        // The API lists parents before their children, so the first ones are a whole tree too.
        short={[...unlisted, ...categoryTree(categories.slice(0, VISIBLE_VALUES), filters)]}
        onChange={onChange}
      />
      <FilterGroup
        title="Price"
        noun="prices"
        values={priceValues(facets, filters)}
        onChange={onChange}
      />
      <FilterGroup
        title="Rating"
        noun="ratings"
        values={ratingValues(facets, filters)}
        onChange={onChange}
      />
      <FilterGroup
        title="Brand"
        noun="brands"
        values={brandValues(facets, filters, names.brand)}
        onChange={onChange}
      />
    </div>
  );
}
