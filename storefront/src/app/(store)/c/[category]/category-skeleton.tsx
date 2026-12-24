import { Skeleton } from "@/components/ui/skeleton";

import { ProductGridSkeleton } from "./product-grid";

export function CategorySkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton variant="text" className="w-48" />
      <Skeleton className="h-10 w-72 max-w-full" />
      <div className="flex min-h-10 items-center justify-between gap-4">
        <Skeleton variant="text" className="w-28" />
        <Skeleton variant="control" className="w-48" />
      </div>
      <ProductGridSkeleton />
    </div>
  );
}
