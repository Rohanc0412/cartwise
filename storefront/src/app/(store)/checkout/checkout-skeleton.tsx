import { Skeleton } from "@/components/ui/skeleton";

export function CheckoutSkeleton() {
  return (
    <div role="status" className="flex flex-col gap-6">
      <span className="sr-only">Putting your items on hold</span>
      <div className="-mt-6 flex h-16 items-center justify-between gap-4 lg:-mt-8">
        <Skeleton className="h-7 w-28" />
        <Skeleton className="size-12 rounded-full" />
      </div>
      <Skeleton className="h-6 w-72 max-w-full" />
      <div className="grid gap-8 lg:grid-cols-3 lg:gap-12">
        <div className="flex flex-col gap-6 lg:col-span-2">
          <Skeleton className="h-8 w-48" />
          {[0, 1, 2, 3].map((field) => (
            <Skeleton key={field} variant="control" />
          ))}
        </div>
        <Skeleton className="h-64 rounded-lg" />
      </div>
    </div>
  );
}
