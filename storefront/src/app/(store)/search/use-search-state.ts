"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";

import { parseSearch, searchHref, type SearchState } from "@/lib/search-params";

export type UpdateSearch = (patch: Partial<SearchState>, options?: { replace?: boolean }) => void;

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("popstate", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("popstate", listener);
  };
}

let lastSearch = "";

/** The query in the address bar. Next.js keeps the page hidden after leaving it: then the last one. */
function readSearch(): string {
  if (window.location.pathname === "/search") lastSearch = window.location.search;
  return lastSearch;
}

/**
 * The URL is the state of the page. Changes go to the history of the browser without a request to
 * the server for the page.
 *
 * This reads the address bar and not useSearchParams, which can stay behind for good: when a second
 * step back comes while Next.js still loads the first one, the hook keeps the URL of the first.
 */
export function useSearchState(): [SearchState, UpdateSearch] {
  const params = useSearchParams();
  const search = useSyncExternalStore(subscribe, readSearch, () => `?${params}`);
  // Links and router.push change the address bar only after the render that brings new params.
  useEffect(notify, [params]);
  const state = useMemo(() => parseSearch(new URLSearchParams(search)), [search]);
  const update = useCallback<UpdateSearch>((patch, { replace = false } = {}) => {
    // Not from `state`, which may be one change behind.
    const current = parseSearch(new URLSearchParams(window.location.search));
    const href = searchHref({ ...current, page: 1, ...patch });
    if (href === window.location.pathname + window.location.search) return;
    if (replace) window.history.replaceState(null, "", href);
    else window.history.pushState(null, "", href);
    notify();
  }, []);
  return [state, update];
}
