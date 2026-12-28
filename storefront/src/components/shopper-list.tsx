"use client";

import { ShopperAvatar } from "@/components/shopper-avatar";
import { Skeleton } from "@/components/ui/skeleton";
import type { Shopper } from "@/lib/session-queries";
import { cn } from "@/lib/utils";

const ROW = "flex w-full items-center gap-4 rounded-md px-3 py-3 text-left";
const SAMPLE_SIZE = 6;

type ShopperListProps = {
  shoppers: Shopper[];
  onChoose: (shopper: Shopper) => void;
  /** Whom the visitor is signed in as. */
  currentId?: string;
  /** Whose sign-in is running; clicks do nothing until it ends. */
  choosingId?: string;
};

/** Shoppers to sign in as; each row is one button. */
export function ShopperList({ shoppers, onChoose, currentId, choosingId }: ShopperListProps) {
  return (
    <ul className="-mx-3 flex flex-col">
      {shoppers.map((shopper) => {
        const { id, display_name: name, top_categories: categories } = shopper;
        const choosing = id === choosingId;
        return (
          <li key={id}>
            <button
              type="button"
              // Not disabled, which would take the focus away.
              aria-disabled={choosingId !== undefined || undefined}
              aria-busy={choosing || undefined}
              aria-current={id === currentId || undefined}
              onClick={() => choosingId === undefined && onChoose(shopper)}
              className={cn(
                ROW,
                "relative cursor-pointer transition-colors focus-ring hover:bg-accent aria-busy:cursor-progress aria-current:bg-accent",
              )}
            >
              <ShopperAvatar name={name} />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-sm font-medium">{name}</span>
                <span className="text-sm text-muted-foreground">
                  {categories.join(", ") || "No favorite categories"}
                </span>
              </span>
              {id === currentId && <span className="shrink-0 text-xs">Signed in</span>}
              {choosing && (
                <span
                  aria-hidden
                  className="absolute inset-x-3 bottom-1 h-0.5 overflow-hidden rounded-full bg-current/25"
                >
                  <span className="block h-full w-1/3 animate-loading-bar rounded-full bg-current motion-reduce:animate-none" />
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function ShopperListSkeleton() {
  return (
    <div role="status" className="-mx-3 flex flex-col">
      <span className="sr-only">Loading shoppers</span>
      {Array.from({ length: SAMPLE_SIZE }, (_, index) => (
        <div key={index} className={ROW}>
          <Skeleton className="size-10 shrink-0 rounded-full" />
          <div className="flex flex-1 flex-col">
            <Skeleton variant="text" className="w-1/3" />
            <Skeleton variant="text" className="w-3/4" />
          </div>
        </div>
      ))}
    </div>
  );
}
