import { Skeleton } from "@/components/ui/skeleton";

export function ProductSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <Skeleton variant="text" className="w-64 max-w-full" />
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2 lg:gap-12">
        <div className="flex flex-col gap-3">
          <Skeleton variant="photo" />
          <div className="flex gap-2 p-1">
            {Array.from({ length: 5 }, (_, index) => (
              <Skeleton key={index} variant="photo" className="w-14" />
            ))}
          </div>
        </div>
        <div className="flex flex-col gap-5">
          <Skeleton variant="text" className="w-24" />
          <Skeleton className="h-16" />
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-10 w-32" />
          <Skeleton className="h-5 w-24" />
          <Skeleton className="h-12 w-72 max-w-full" />
        </div>
      </div>
    </div>
  );
}
