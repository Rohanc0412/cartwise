"use client";

import { ErrorState } from "@/components/error-state";
import { Button } from "@/components/ui/button";

const count = new Intl.NumberFormat("en-US");

type LoadMoreProps = {
  /** The result of useInfiniteQuery. */
  query: {
    hasNextPage: boolean;
    isFetchingNextPage: boolean;
    isFetchNextPageError: boolean;
    fetchNextPage: () => unknown;
  };
  shown: number;
  total: number;
  /** What the list holds: "products". */
  noun: string;
};

/** The end of a long list: how much of it is on the page, and a button for the next part. */
export function LoadMore({ query, shown, total, noun }: LoadMoreProps) {
  const loadMore = () => void query.fetchNextPage();
  return (
    <div className="flex flex-col items-center gap-4">
      <p role="status" className="text-sm text-muted-foreground tabular-nums">
        Showing {count.format(shown)} of {count.format(total)} {noun}
      </p>
      {query.isFetchNextPageError ? (
        <ErrorState
          title={`More ${noun} didn't load`}
          onRetry={loadMore}
          retrying={query.isFetchingNextPage}
        />
      ) : (
        query.hasNextPage && (
          <Button variant="outline" size="lg" onClick={loadMore} loading={query.isFetchingNextPage}>
            Load more {noun}
          </Button>
        )
      )}
    </div>
  );
}
