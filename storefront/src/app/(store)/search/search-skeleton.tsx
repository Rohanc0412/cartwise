import { ProductCardSkeleton } from "@/components/product-card";
import { Skeleton } from "@/components/ui/skeleton";

import { COLUMNS, RESULT_GRID, RESULTS, SIDEBAR } from "./layout-classes";

export function ResultGridSkeleton() {
  return (
    <div className={RESULT_GRID}>
      {Array.from({ length: 12 }, (_, index) => (
        <ProductCardSkeleton key={index} brand={false} />
      ))}
    </div>
  );
}

export function FiltersSkeleton() {
  return (
    <div className="flex flex-col gap-8">
      {[8, 8, 5].map((rows, group) => (
        <div key={group} className="flex flex-col gap-4">
          <Skeleton className="h-4 w-20" />
          {Array.from({ length: rows }, (_, row) => (
            <Skeleton key={row} variant="text" className={row % 2 ? "w-2/3" : "w-full"} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SearchSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton className="h-12 w-full max-w-3xl rounded-md" />
      <Skeleton className="h-8 w-72 max-w-full" />
      <div className={COLUMNS}>
        <div className={SIDEBAR}>
          <FiltersSkeleton />
        </div>
        <div className={RESULTS}>
          <div className="flex min-h-10 items-center justify-between gap-4">
            <Skeleton variant="text" className="w-28" />
            <Skeleton variant="control" className="w-48" />
          </div>
          <ResultGridSkeleton />
        </div>
      </div>
    </div>
  );
}
