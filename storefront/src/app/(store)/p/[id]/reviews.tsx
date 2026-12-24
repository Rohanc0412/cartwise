"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { MessageSquareIcon } from "lucide-react";
import { useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { OptionSelect } from "@/components/option-select";
import { ReviewCard, ReviewCardSkeleton } from "@/components/review-card";
import type { components } from "@/lib/api/commerce-api";
import {
  DEFAULT_REVIEW_SORT,
  fetchReviews,
  REVIEW_SORTS,
  type ReviewPage,
  type ReviewSort,
} from "@/lib/catalog-queries";

const STAR_FILTERS = {
  // Keys like "5" would jump ahead of "all", because objects list number keys first.
  all: "All stars",
  "5 stars": "5 stars",
  "4 stars": "4 stars",
  "3 stars": "3 stars",
  "2 stars": "2 stars",
  "1 star": "1 star",
};

type ReviewsProps = {
  productId: string;
  /** In the default sort without a filter, rendered by the server. */
  firstPage: ReviewPage;
  summary: components["schemas"]["RatingSummary"];
};

export function Reviews({ productId, firstPage, summary }: ReviewsProps) {
  const [sort, setSort] = useState<ReviewSort>(DEFAULT_REVIEW_SORT);
  const [filter, setFilter] = useState<keyof typeof STAR_FILTERS>("all");
  const star = filter === "all" ? null : (filter[0] as keyof typeof summary.stars);
  const rating = star ? Number(star) : null;
  const query = useInfiniteQuery({
    queryKey: ["reviews", productId, sort, rating],
    queryFn: ({ pageParam, signal }) => fetchReviews({ productId, sort, rating }, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    initialData:
      sort === DEFAULT_REVIEW_SORT && rating === null
        ? { pages: [firstPage], pageParams: [null] }
        : undefined,
  });
  const reviews = query.data?.pages.flatMap((page) => page.items);

  let list;
  if (query.isPending) {
    list = (
      <div className="flex flex-col gap-8">
        {Array.from({ length: 4 }, (_, index) => (
          <ReviewCardSkeleton key={index} />
        ))}
      </div>
    );
  } else if (!reviews) {
    list = (
      <ErrorState
        title="Reviews didn't load"
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (reviews.length === 0) {
    list = (
      <EmptyState
        icon={MessageSquareIcon}
        title={`No reviews with ${filter}`}
        description="Choose another number of stars to read the other reviews."
      />
    );
  } else {
    list = (
      <>
        <ul className="flex flex-col divide-y">
          {reviews.map((review) => (
            <li key={review.id} className="py-6 first:pt-0">
              <ReviewCard review={review} />
            </li>
          ))}
        </ul>
        <LoadMore
          query={query}
          shown={reviews.length}
          total={star ? (summary.stars[star] ?? 0) : summary.review_count}
          noun="reviews"
        />
      </>
    );
  }

  return (
    <div className="flex flex-col gap-8">
      <div className="grid grid-cols-2 gap-x-3 sm:flex sm:gap-x-6">
        <OptionSelect label="Sort by" value={sort} options={REVIEW_SORTS} onValueChange={setSort} />
        <OptionSelect label="Show" value={filter} options={STAR_FILTERS} onValueChange={setFilter} />
      </div>
      {list}
    </div>
  );
}
