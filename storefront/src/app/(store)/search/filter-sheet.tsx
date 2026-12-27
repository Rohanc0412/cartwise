"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { SlidersHorizontalIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import {
  hasFilters,
  NO_FILTERS,
  type SearchFilters,
  type SearchState,
  totalLabel,
} from "@/lib/search-params";
import { resultsQuery } from "@/lib/search-queries";

import { Filters } from "./filters";
import { FiltersSkeleton } from "./search-skeleton";

type DraftProps = { state: SearchState; onApply: (filters: SearchFilters) => void };

/** Collects changes and shows their counts; the page behind it waits for "Apply". */
function Draft({ state, onApply }: DraftProps) {
  const [filters, setFilters] = useState<SearchFilters>(() => ({
    category: state.category,
    brand: state.brand,
    minPrice: state.minPrice,
    maxPrice: state.maxPrice,
    rating: state.rating,
  }));
  // The first page of what "Apply" will show, so it is there at once.
  const { data, isError } = useQuery({
    ...resultsQuery({ ...state, ...filters }, 1),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <SheetBody>
        {data || isError ? (
          <div className="-mx-2">
            <Filters
              filters={filters}
              facets={data?.facets ?? null}
              onChange={(patch) => setFilters({ ...filters, ...patch })}
            />
          </div>
        ) : (
          <FiltersSkeleton />
        )}
      </SheetBody>
      <SheetFooter className="-mx-6 -mb-6 gap-3 border-t px-6 py-4">
        <div className="flex min-h-8 items-center justify-between gap-4">
          <p role="status" className="text-sm text-muted-foreground tabular-nums">
            {data && totalLabel(data.total, state.mode)}
          </p>
          {hasFilters(filters) && (
            <Button variant="link" size="sm" className="px-0" onClick={() => setFilters(NO_FILTERS)}>
              Clear all
            </Button>
          )}
        </div>
        <Button size="lg" onClick={() => onApply(filters)}>
          Apply
        </Button>
      </SheetFooter>
    </>
  );
}

type FilterSheetProps = DraftProps & { activeCount: number };

/** The filters on phones and tablets. */
export function FilterSheet({ state, activeCount, onApply }: FilterSheetProps) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="outline" className="lg:hidden">
          <SlidersHorizontalIcon aria-hidden />
          Filters
          {activeCount > 0 && (
            <span className="tabular-nums">
              <span aria-hidden>({activeCount})</span>
              <span className="sr-only">, {activeCount} active</span>
            </span>
          )}
        </Button>
      </SheetTrigger>
      <SheetContent side="left">
        <SheetHeader>
          <SheetTitle>Filters</SheetTitle>
          <SheetDescription className="sr-only">
            Choose filters, then apply them to the results.
          </SheetDescription>
        </SheetHeader>
        {/* Mounted only while the sheet is open, so every opening starts from the URL. */}
        <Draft
          state={state}
          onApply={(filters) => {
            onApply(filters);
            setOpen(false);
          }}
        />
      </SheetContent>
    </Sheet>
  );
}
