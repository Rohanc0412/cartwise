"use client";

import { useQuery } from "@tanstack/react-query";
import { SearchXIcon } from "lucide-react";
import type { ReactNode } from "react";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";
import { DEFAULT_MODE, hasFilters, NO_FILTERS, type SearchState } from "@/lib/search-params";
import { suggestionsQuery } from "@/lib/search-queries";
import { suggestSpelling } from "@/lib/search-text";

import type { UpdateSearch } from "./use-search-state";

function advice(filtered: boolean, exact: boolean): string {
  if (filtered && exact) {
    return "This search needs every word in the product, and your filters narrow it further.";
  }
  if (filtered) return "No product fits these filters. Remove some to see more.";
  if (exact) return "This search needs every word in the product. The default search also finds products described in other words.";
  return "Check the spelling, or try fewer or more general words.";
}

type NoResultsProps = { search: SearchState; onSearch: UpdateSearch; popular: ReactNode };

export function NoResults({ search, onSearch, popular }: NoResultsProps) {
  const { data: suggestions } = useQuery(suggestionsQuery(search.q));
  const spelling = suggestSpelling(search.q, suggestions?.map(({ label }) => label) ?? []);
  const filtered = hasFilters(search);
  const otherMode = search.mode !== DEFAULT_MODE;
  return (
    <div className="flex flex-col gap-12">
      <EmptyState
        icon={SearchXIcon}
        title={`No results for “${search.q}”`}
        description={advice(filtered, search.mode === "keyword")}
        action={
          <div className="flex flex-col items-start gap-4">
            {spelling && (
              <p>
                Did you mean{" "}
                <button
                  type="button"
                  onClick={() => onSearch({ q: spelling })}
                  className="cursor-pointer rounded-sm font-medium text-primary underline underline-offset-4 focus-ring"
                >
                  {spelling}
                </button>
                ?
              </p>
            )}
            {(filtered || otherMode) && (
              <div className="flex flex-wrap gap-3">
                {filtered && (
                  <Button variant="outline" onClick={() => onSearch(NO_FILTERS)}>
                    Remove the filters
                  </Button>
                )}
                {otherMode && (
                  <Button variant="outline" onClick={() => onSearch({ mode: DEFAULT_MODE })}>
                    Use the default search
                  </Button>
                )}
              </div>
            )}
          </div>
        }
      />
      {popular}
    </div>
  );
}
