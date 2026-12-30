"use client";

import { useQueries } from "@tanstack/react-query";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";

import { AddToCartButton } from "@/components/add-to-cart-button";
import { ErrorState } from "@/components/error-state";
import { ProductCard, ProductCardSkeleton } from "@/components/product-card";
import { resultsKey, type SearchState } from "@/lib/search-params";
import { RESULTS_PER_PAGE, resultsQuery } from "@/lib/search-queries";
import { cn } from "@/lib/utils";

import { RESULT_GRID } from "./layout-classes";

const OVERSCAN_ROWS = 3;
/** The page in the URL follows the scrolling once it rests. */
const PLACE_DELAY_MS = 200;
/** Leaves room for the toolbar, which sticks to the top on small screens. */
const SCROLL_PADDING = 80;
/** Price, title and rating of a card. Rows are also measured, for shoppers with a bigger font. */
const TEXT_HEIGHT = 120;

type Metrics = { columns: number; rowGap: number; cardWidth: number; top: number };

function measure(grid: HTMLElement): Metrics | null {
  if (grid.clientWidth === 0) return null; // Next.js keeps the page hidden after leaving it.
  const style = getComputedStyle(grid);
  const widths = style.gridTemplateColumns.split(" ");
  return {
    columns: widths.length,
    rowGap: parseFloat(style.rowGap),
    cardWidth: parseFloat(widths[0]),
    top: Math.round(grid.getBoundingClientRect().top + window.scrollY),
  };
}

const sameMetrics = (a: Metrics | null, b: Metrics | null) =>
  a === b || (a !== null && b !== null && Object.keys(a).every((key) => a[key as keyof Metrics] === b[key as keyof Metrics]));

/** Where the screen was: this row, scrolled by this much past its start. */
type Place = { columns: number; row: number; offset: number };

const placeKey = () => `search-place:${window.location.search}`;

/**
 * The URL has only the page, which is enough for a link. For a reload and the back button, the tab
 * also remembers the exact place. Without storage, they open at the start of the page.
 */
function savePlace(place: Place) {
  try {
    sessionStorage.setItem(placeKey(), JSON.stringify(place));
  } catch {}
}

function readPlace(): Place | null {
  try {
    return JSON.parse(sessionStorage.getItem(placeKey()) ?? "null") as Place | null;
  } catch {
    return null;
  }
}

/** The columns and the size of the grid; null on the server and while React starts. */
function useMetrics(ref: React.RefObject<HTMLElement | null>) {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  useLayoutEffect(() => {
    const grid = ref.current!;
    const update = () => {
      const next = measure(grid);
      if (next) setMetrics((current) => (sameMetrics(current, next) ? current : next));
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(grid);
    // Chips above the grid move it without changing its size.
    observer.observe(document.body);
    return () => observer.disconnect();
  }, [ref]);
  return metrics;
}

type ResultGridProps = {
  /** The search whose results are shown. */
  search: SearchState;
  total: number;
  /** Newer results are on their way. */
  stale: boolean;
  /** The page of the URL. */
  page: number;
  onPageChange: (page: number) => void;
};

/**
 * All results in one long grid, with only the rows near the screen on the page and only their
 * pages loaded. The whole height is there from the start, so the scrollbar tells the truth and a
 * link to page 20 loads just that page.
 *
 * The server renders the page of the URL as a normal grid, because it does not know the number of
 * columns. In the browser, padding takes the place of the rows that are left out.
 */
export function ResultGrid({ search, total, stale, page, onPageChange }: ResultGridProps) {
  const lastPage = Math.max(1, Math.ceil(total / RESULTS_PER_PAGE));
  const startPage = Math.min(page, lastPage);
  const key = resultsKey(search);
  const gridRef = useRef<HTMLUListElement>(null);
  const metrics = useMetrics(gridRef);
  const columns = metrics?.columns ?? 1;

  const virtualizer = useWindowVirtualizer({
    count: metrics ? Math.ceil(total / columns) : 0,
    estimateSize: () => (metrics?.cardWidth ?? 0) + TEXT_HEIGHT,
    gap: metrics?.rowGap ?? 0,
    scrollMargin: metrics?.top ?? 0,
    scrollPaddingStart: SCROLL_PADDING,
    overscan: OVERSCAN_ROWS,
    // Sizes measured with another number of columns are of no use.
    getItemKey: (row) => `${columns}-${row}`,
  });
  const rows = virtualizer.getVirtualItems();
  const virtual = metrics !== null && rows.length > 0;

  const first = virtual ? rows[0].index * columns : (startPage - 1) * RESULTS_PER_PAGE;
  const end = Math.min(
    total,
    virtual ? (rows[rows.length - 1].index + 1) * columns : first + RESULTS_PER_PAGE,
  );
  const pages: number[] = [];
  for (let at = Math.floor(first / RESULTS_PER_PAGE); at * RESULTS_PER_PAGE < end; at++) {
    pages.push(at + 1);
  }
  const queries = useQueries({ queries: pages.map((number) => resultsQuery(search, number)) });
  const itemAt = (index: number) =>
    queries[Math.floor(index / RESULTS_PER_PAGE) - pages[0] + 1]?.data?.items[
      index % RESULTS_PER_PAGE
    ];
  const failed = queries.filter(({ isError }) => isError);

  const top = metrics?.top ?? 0;
  const padding = virtual
    ? {
        paddingTop: rows[0].start - top,
        paddingBottom: Math.max(
          0,
          virtualizer.getTotalSize() - (rows[rows.length - 1].end - top),
        ),
      }
    : undefined;

  /** The first row that is at least half visible. */
  function rowOnScreen() {
    const line = window.scrollY + SCROLL_PADDING;
    return virtualizer.getVirtualItems().find((row) => row.start + row.size / 2 > line);
  }

  const showStart = useEffectEvent((opening: boolean) => {
    const place = readPlace();
    if (place && place.columns === columns && startPage > 1) {
      const [start] = virtualizer.getOffsetForIndex(place.row, "start") ?? [0];
      virtualizer.scrollToOffset(start + SCROLL_PADDING + place.offset);
    } else if (startPage > 1) {
      virtualizer.scrollToIndex(((startPage - 1) * RESULTS_PER_PAGE) / columns, { align: "start" });
    } else if (!opening && window.scrollY > top) {
      // A page that opens at its start stays where the browser puts it.
      window.scrollTo({ top: Math.max(0, top - SCROLL_PADDING) });
    }
  });
  // For new results, and when the page is shown again: go to the place that the URL names.
  const ready = metrics !== null;
  const shownKey = useRef<string>(undefined);
  useLayoutEffect(() => {
    if (!ready) return;
    showStart(shownKey.current === undefined || shownKey.current === key);
    shownKey.current = key;
  }, [ready, key]);

  const reportPlace = useEffectEvent(() => {
    const row = virtual && !stale ? rowOnScreen() : undefined;
    if (!row) return;
    onPageChange(Math.floor((row.index * columns) / RESULTS_PER_PAGE) + 1);
    savePlace({ columns, row: row.index, offset: window.scrollY - row.start });
  });
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const onScroll = () => {
      clearTimeout(timer);
      timer = setTimeout(reportPlace, PLACE_DELAY_MS);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      clearTimeout(timer);
      window.removeEventListener("scroll", onScroll);
    };
  }, []);

  return (
    <div className="flex flex-col gap-4">
      <ul
        ref={gridRef}
        aria-busy={stale}
        data-virtual-list
        style={padding}
        className={cn(RESULT_GRID, "transition-opacity", stale && "opacity-50")}
      >
        {Array.from({ length: Math.max(0, end - first) }, (_, offset) => {
          const index = first + offset;
          const item = itemAt(index);
          const startsRow = virtual && index % columns === 0;
          return (
            <li
              key={item?.id ?? `empty-${index}`}
              // All cards of a row are as high as the highest, so the first one tells the height.
              ref={startsRow ? virtualizer.measureElement : undefined}
              data-index={startsRow ? index / columns : undefined}
              aria-setsize={total}
              aria-posinset={index + 1}
            >
              {item ? (
                <ProductCard
                  product={item}
                  href={`/p/${item.id}`}
                  query={search.q}
                  preload={index < 4}
                  action={<AddToCartButton product={item} />}
                />
              ) : (
                <ProductCardSkeleton brand={false} />
              )}
            </li>
          );
        })}
      </ul>
      {failed.length > 0 && (
        <div className="sticky bottom-4 z-10">
          <ErrorState
            title="Some products didn't load"
            onRetry={() => failed.forEach((query) => void query.refetch())}
            retrying={failed.some(({ isFetching }) => isFetching)}
          />
        </div>
      )}
    </div>
  );
}
