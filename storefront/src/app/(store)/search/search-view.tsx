"use client";

import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useRef, useState } from "react";

import { ErrorState } from "@/components/error-state";
import { FilterChip } from "@/components/filter-chip";
import { OptionSelect } from "@/components/option-select";
import { Button } from "@/components/ui/button";
import {
  DEFAULT_MODE,
  NO_FILTERS,
  resultsKey,
  SEARCH_SORTS,
  type SearchMode,
  type SearchState,
  totalLabel,
} from "@/lib/search-params";
import { type Facets, resultsQuery } from "@/lib/search-queries";
import { cn } from "@/lib/utils";

import { FilterSheet } from "./filter-sheet";
import { Filters, useActiveFilters } from "./filters";
import { COLUMNS, RESULTS, SIDEBAR } from "./layout-classes";
import { NoResults } from "./no-results";
import { ResultGrid } from "./result-grid";
import { SearchField } from "./search-field";
import { FiltersSkeleton, ResultGridSkeleton } from "./search-skeleton";
import { type UpdateSearch, useSearchState } from "./use-search-state";

/** Only links lead to these modes, so a chip shows that one is on and removes it. */
const MODE_LABELS: Partial<Record<SearchMode, string>> = {
  keyword: "Exact words only",
  semantic: "By meaning only",
};

type Loaded = {
  key: string;
  search: SearchState;
  total: number;
  /** Set when the sort left out all but this many of the best matches. */
  sortDepth: number | null;
  facets: Facets | null;
};

/** `popular` shows when there is nothing else to show. */
export function SearchView({ popular }: { popular: ReactNode }) {
  const [state, update] = useSearchState();
  return (
    <div className="flex flex-col gap-6">
      <SearchField q={state.q} onSearch={update} />
      {state.q ? (
        <Results state={state} update={update} popular={popular} />
      ) : (
        <>
          <div className="flex flex-col gap-1">
            <h1 className="text-2xl font-semibold">Search the store</h1>
            <p className="max-w-prose text-muted-foreground">
              Describe what you need in your own words, or type a name, brand or size.
            </p>
          </div>
          {popular}
        </>
      )}
    </div>
  );
}

type ResultsProps = { state: SearchState; update: UpdateSearch; popular: ReactNode };

function Results({ state, update, popular }: ResultsProps) {
  const key = resultsKey(state);
  const query = useQuery(resultsQuery(state, state.page));
  // The last results stay on the page until the next ones are complete.
  const [last, setLast] = useState<Loaded | null>(null);
  const loaded: Loaded | null =
    last?.key !== key && query.data
      ? {
          key,
          search: state,
          total: query.data.total,
          sortDepth: query.data.sort_depth,
          facets: query.data.facets,
        }
      : last;
  if (loaded !== last) setLast(loaded);
  const stale = loaded !== null && loaded.key !== key;
  const failed = query.isError && loaded?.key !== key;

  // Without results there is nothing to sort, and only active filters are worth a sidebar.
  const empty = loaded?.total === 0 && !failed;

  const totalText = loaded && !failed ? totalLabel(loaded.total, loaded.search.mode) : "";

  const headingRef = useRef<HTMLHeadingElement>(null);
  const facets = loaded?.facets ?? null;
  const active = useActiveFilters(state, facets);
  const mode = MODE_LABELS[state.mode];
  const chips = [
    ...active,
    ...(mode ? [{ name: "mode", label: mode, without: { mode: DEFAULT_MODE } }] : []),
  ];

  /** The pressed chip is gone afterwards, so the focus needs another place. */
  function removeChips(patch: Partial<SearchState>) {
    update(patch);
    headingRef.current?.focus({ preventScroll: true });
  }

  let results: ReactNode;
  if (failed) {
    results = (
      <ErrorState
        title="The results didn't load"
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (!loaded) {
    results = <ResultGridSkeleton />;
  } else if (loaded.total === 0) {
    results = (
      <div aria-busy={stale} className={cn("transition-opacity", stale && "opacity-50")}>
        <NoResults search={loaded.search} onSearch={update} popular={popular} />
      </div>
    );
  } else {
    results = (
      <ResultGrid
        search={loaded.search}
        total={loaded.total}
        stale={stale}
        page={state.page}
        onPageChange={(page) => update({ page }, { replace: true })}
      />
    );
  }

  return (
    <>
      <h1
        ref={headingRef}
        tabIndex={-1}
        className={cn(
          "text-2xl font-semibold outline-none wrap-anywhere",
          // The empty state says it better.
          empty && "sr-only",
        )}
      >
        Results for “{state.q}”
      </h1>
      <div className={COLUMNS}>
        <section
          aria-label="Filters"
          className={cn(
            SIDEBAR,
            empty && active.length === 0 && "lg:hidden",
            "sticky top-0 -my-4 -ml-3 max-h-dvh overflow-y-auto py-4 pr-1 pl-1",
          )}
        >
          <h2 className="sr-only">Filters</h2>
          {loaded || failed ? (
            <Filters filters={state} facets={facets} onChange={(patch) => update(patch)} />
          ) : (
            <FiltersSkeleton />
          )}
        </section>
        <section aria-label="Results" className={RESULTS}>
          <p role="status" className="sr-only">
            {totalText}
          </p>
          {!(empty && active.length === 0) && (
            <div
              className={cn(
                "sticky top-0 z-10 -mx-4 flex min-h-10 items-center justify-between gap-4 bg-background px-4 py-2 sm:-mx-6 sm:px-6 lg:static lg:mx-0 lg:p-0",
                empty && "lg:hidden",
              )}
            >
              <div className="flex items-center gap-4">
                <FilterSheet
                  state={state}
                  activeCount={active.length}
                  onApply={(filters) => update(filters)}
                />
                {!empty && (
                  <p
                    aria-hidden
                    className="hidden text-sm text-muted-foreground tabular-nums sm:block"
                  >
                    {totalText}
                  </p>
                )}
              </div>
              {!empty && (
                <div className="w-48 sm:w-auto">
                  <OptionSelect
                    label="Sort by"
                    value={state.sort}
                    options={SEARCH_SORTS}
                    onValueChange={(sort) => update({ sort })}
                  />
                </div>
              )}
            </div>
          )}
          {loaded && !failed && loaded.sortDepth !== null && (
            <p className="text-sm text-muted-foreground sm:text-right">
              Showing the {loaded.sortDepth} best matches, sorted by{" "}
              {loaded.search.sort === "rating" ? "rating" : "price"}
            </p>
          )}
          {chips.length > 0 && (
            <ul aria-label="Active filters" className="flex flex-wrap items-center gap-2">
              {chips.map(({ name, label, without }) => (
                <li key={name} className="max-w-full">
                  <FilterChip label={label} onRemove={() => removeChips(without)} />
                </li>
              ))}
              <li>
                <Button
                  variant="link"
                  size="sm"
                  className="px-2"
                  onClick={() => removeChips({ ...NO_FILTERS, mode: DEFAULT_MODE })}
                >
                  Clear all
                </Button>
              </li>
            </ul>
          )}
          {/* Phones have no room for the count next to the buttons. */}
          {!empty && (
            <p aria-hidden className="text-sm text-muted-foreground tabular-nums sm:hidden">
              {totalText}
            </p>
          )}
          <h2 className="sr-only">Products</h2>
          {results}
        </section>
      </div>
    </>
  );
}
