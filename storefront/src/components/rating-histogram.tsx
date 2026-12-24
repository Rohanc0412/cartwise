import type { components } from "@/lib/api/commerce-api";

const count = new Intl.NumberFormat("en-US");
const STARS = ["5", "4", "3", "2", "1"] as const;

type RatingHistogramProps = { stars: components["schemas"]["RatingSummary"]["stars"] };

/** How many reviews gave each number of stars. */
export function RatingHistogram({ stars }: RatingHistogramProps) {
  const total = STARS.reduce((sum, star) => sum + (stars[star] ?? 0), 0);
  return (
    <ul aria-label="Reviews by stars" className="flex flex-col gap-2 text-sm">
      {STARS.map((star) => {
        const reviews = stars[star] ?? 0;
        const percent = total === 0 ? 0 : (reviews / total) * 100;
        return (
          <li key={star} className="flex items-center gap-3">
            <span className="w-12 shrink-0">
              {star} {star === "1" ? "star" : "stars"}
            </span>
            <span aria-hidden className="h-2 flex-1 overflow-hidden rounded-full bg-muted">
              <span
                className="block h-full rounded-full bg-foreground"
                style={{ width: `${percent}%` }}
              />
            </span>
            <span className="w-14 shrink-0 text-right text-muted-foreground tabular-nums">
              {count.format(reviews)}
              <span className="sr-only"> {reviews === 1 ? "review" : "reviews"}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
