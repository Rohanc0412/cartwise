import { StarIcon } from "lucide-react";

import { cn } from "@/lib/utils";

const count = new Intl.NumberFormat("en-US");
const STARS = [1, 2, 3, 4, 5];

type RatingStarsProps = {
  /** From 0 to 5. */
  value: number;
  /** How many ratings the value is the average of. Leave it out for the stars of one review. */
  count?: number;
  size?: "sm" | "md";
  className?: string;
};

export function RatingStars({ value, count: ratings, size = "sm", className }: RatingStarsProps) {
  const textSize = size === "sm" ? "text-xs" : "text-sm";
  if (ratings === 0) {
    return <p className={cn("text-muted-foreground", textSize, className)}>No ratings yet</p>;
  }

  // The label has the exact value; the stars show the nearest half.
  const filled = Math.round(value * 2) / 2;
  const source =
    ratings === undefined
      ? ""
      : ` from ${count.format(ratings)} ${ratings === 1 ? "rating" : "ratings"}`;
  const label = `Rated ${value} out of 5${source}`;
  const star = cn("shrink-0", size === "sm" ? "size-3.5" : "size-5");

  return (
    <div role="img" aria-label={label} className={cn("flex items-center gap-1.5", className)}>
      <span className="flex gap-px">
        {STARS.map((position) => {
          const fill = filled >= position ? "full" : filled >= position - 0.5 ? "half" : "empty";
          return (
            <span key={position} data-star={fill} className="relative">
              <StarIcon className={cn(star, "fill-border stroke-none")} />
              {fill !== "empty" && (
                <span
                  className={cn("absolute inset-y-0 left-0 overflow-hidden", fill === "half" ? "w-1/2" : "w-full")}
                >
                  <StarIcon className={cn(star, "fill-foreground stroke-none")} />
                </span>
              )}
            </span>
          );
        })}
      </span>
      {ratings !== undefined && (
        <span className={cn("text-muted-foreground tabular-nums", textSize)}>
          {count.format(ratings)}
        </span>
      )}
    </div>
  );
}
