"use client";

import { SearchIcon } from "lucide-react";
import { useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export const SEARCH_FORM =
  "relative order-last flex w-full gap-2 lg:order-none lg:w-auto lg:flex-1";

const subscribe = () => () => {};

/** The keys of the command palette, inside the search box on wide screens. */
export function SearchShortcut() {
  const mac = useSyncExternalStore(
    subscribe,
    () => /mac|iphone|ipad/i.test(navigator.platform),
    () => false,
  );
  return (
    <kbd
      aria-hidden
      className="pointer-events-none absolute inset-y-0 right-3 my-auto hidden h-6 items-center rounded-sm border px-1.5 font-sans text-xs text-muted-foreground lg:flex"
    >
      {mac ? "⌘K" : "Ctrl K"}
    </kbd>
  );
}

/** The search box of the header while the page is not known yet; it already works as a form. */
export function SearchForm() {
  return (
    <form action="/search" role="search" className={SEARCH_FORM}>
      <div className="relative flex-1">
        <Input
          type="search"
          name="q"
          required
          aria-label="Search products"
          placeholder="Search products"
        />
        <SearchShortcut />
      </div>
      <Button type="submit" variant="secondary" size="icon" aria-label="Search">
        <SearchIcon aria-hidden />
      </Button>
    </form>
  );
}
