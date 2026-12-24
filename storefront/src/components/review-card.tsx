import { FoldableText } from "@/components/foldable-text";
import { RatingStars } from "@/components/rating-stars";
import { Skeleton } from "@/components/ui/skeleton";
import type { components } from "@/lib/api/commerce-api";

const number = new Intl.NumberFormat("en-US");
// A fixed time zone, so the server and the browser print the same day.
const day = new Intl.DateTimeFormat("en-US", { dateStyle: "long", timeZone: "UTC" });

export function ReviewCard({ review }: { review: components["schemas"]["Review"] }) {
  const votes = review.helpful_votes;
  return (
    <article className="flex flex-col items-start gap-2">
      <RatingStars value={review.rating} />
      <h3 className="font-medium wrap-anywhere">{review.title}</h3>
      <p className="text-sm text-muted-foreground">
        <time dateTime={review.timestamp}>{day.format(new Date(review.timestamp))}</time>
        {review.verified_purchase && " · Verified purchase"}
      </p>
      <FoldableText text={review.text} moreLabel="Read the full review" />
      {votes > 0 && (
        <p className="text-sm text-muted-foreground">
          {number.format(votes)} {votes === 1 ? "person" : "people"} found this helpful
        </p>
      )}
    </article>
  );
}

export function ReviewCardSkeleton() {
  return (
    <div aria-hidden className="flex flex-col gap-2">
      <Skeleton className="h-4 w-20" />
      <Skeleton variant="text" className="w-1/2" />
      <Skeleton variant="text" className="w-1/3" />
      <div className="max-w-prose">
        <Skeleton variant="text" />
        <Skeleton variant="text" />
        <Skeleton variant="text" className="w-2/3" />
      </div>
    </div>
  );
}
