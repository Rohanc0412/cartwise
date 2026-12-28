import { initials } from "@/lib/initials";
import { cn } from "@/lib/utils";

/** The initials in a circle. Decoration only, so the name must be next to it or in a label. */
export function ShopperAvatar({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "flex size-10 shrink-0 items-center justify-center rounded-full border bg-secondary text-sm font-medium text-secondary-foreground",
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
