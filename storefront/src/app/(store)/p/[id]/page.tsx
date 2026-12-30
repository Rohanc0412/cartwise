import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Breadcrumb } from "@/components/breadcrumb";
import { EmptyState } from "@/components/empty-state";
import { FoldableText } from "@/components/foldable-text";
import { PhotoGallery } from "@/components/photo-gallery";
import { Price } from "@/components/price";
import { RatingHistogram } from "@/components/rating-histogram";
import { RatingStars } from "@/components/rating-stars";
import { ReviewCardSkeleton } from "@/components/review-card";
import { StockStatus } from "@/components/stock-status";
import type { components } from "@/lib/api/commerce-api";
import { getProduct } from "@/lib/catalog";
import { categoryHref } from "@/lib/categories";
import { DEFAULT_REVIEW_SORT, fetchReviews } from "@/lib/catalog-queries";

import { BuyBox } from "./buy-box";
import { ProductSkeleton } from "./product-skeleton";
import { Reviews } from "./reviews";

type ProductDetail = components["schemas"]["ProductDetail"];

const count = new Intl.NumberFormat("en-US");

/** The first 160 characters or so, cut between words. */
function summarize(product: ProductDetail): string {
  const text = [product.description, ...product.features].join(" ").replace(/\s+/g, " ").trim();
  if (!text) return `Price, ratings and reviews of ${product.title}.`;
  return text.length <= 160 ? text : `${text.slice(0, 160).replace(/\s+\S*$/, "")}…`;
}

/** The page waits for its metadata, which decides the status. Without this, next dev reports that. */
export const instant = false;

export async function generateMetadata({ params }: PageProps<"/p/[id]">): Promise<Metadata> {
  const { id } = await params;
  // On an error the page shows its error state; the title is then that of the store.
  const product = await getProduct(id).catch(() => undefined);
  if (product === undefined) return {};
  // Before the response starts, so its status is 404.
  if (!product) notFound();
  const { title } = product;
  const description = summarize(product);
  const images = product.images.slice(0, 1).map((url) => ({ url, alt: title }));
  return {
    title,
    description,
    openGraph: { title, description, images, siteName: "Cartwise", type: "website" },
  };
}

async function ReviewSection({ product }: { product: ProductDetail }) {
  const filter = { productId: product.id, sort: DEFAULT_REVIEW_SORT, rating: null };
  return (
    <Reviews
      productId={product.id}
      firstPage={await fetchReviews(filter)}
      summary={product.rating_summary}
    />
  );
}

/**
 * The skeleton is here and not in loading.tsx: a boundary around the whole page would also hold the
 * 404 of generateMetadata, and the response would start with status 200.
 */
export default function ProductPage(props: PageProps<"/p/[id]">) {
  return (
    <Suspense fallback={<ProductSkeleton />}>
      <Product {...props} />
    </Suspense>
  );
}

async function Product({ params }: PageProps<"/p/[id]">) {
  const product = await getProduct((await params).id);
  if (!product) notFound();
  const { rating_summary: summary } = product;
  // Many descriptions start with their own heading, which the page already has.
  const description = product.description.replace(/^\s*product description\s*\n/i, "").trim();

  return (
    <div className="flex flex-col gap-6">
      <Breadcrumb
        items={[
          { label: "Home", href: "/" },
          ...product.category_path.map((category) => ({
            label: category.name,
            href: categoryHref(category),
          })),
        ]}
      />

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2 lg:gap-12">
        <PhotoGallery images={product.images} title={product.title} />
        <div className="flex flex-col gap-6">
          <div className="flex flex-col gap-3">
            {product.brand && <p className="text-sm text-muted-foreground">{product.brand.name}</p>}
            <h1 className="text-2xl leading-8 font-semibold wrap-anywhere">{product.title}</h1>
            <RatingStars size="md" value={summary.average} count={summary.rating_count} />
          </div>
          <div className="flex flex-col gap-3">
            <Price size="lg" amount={product.price} />
            <StockStatus status={product.stock_status} />
          </div>
          <BuyBox
            product={{
              id: product.id,
              title: product.title,
              price: product.price,
              image_url: product.images[0] ?? null,
            }}
            soldOut={product.stock_status === "sold_out"}
          />
          {product.features.length > 0 && (
            <section aria-labelledby="features-title" className="flex flex-col gap-3 border-t pt-6">
              <h2 id="features-title" className="text-xl font-semibold">
                Features
              </h2>
              <ul className="flex max-w-prose list-disc flex-col gap-2 pl-5 wrap-anywhere marker:text-muted-foreground">
                {product.features.map((feature, index) => (
                  <li key={index}>{feature}</li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>

      {description && (
        <section
          aria-labelledby="description-title"
          className="mt-6 grid gap-4 border-t pt-8 lg:grid-cols-3 lg:gap-12"
        >
          <h2 id="description-title" className="text-2xl font-semibold">
            Description
          </h2>
          <div className="lg:col-span-2">
            <FoldableText text={description} moreLabel="Read the full description" />
          </div>
        </section>
      )}

      <section
        aria-labelledby="reviews-title"
        className="mt-6 grid gap-8 border-t pt-8 lg:grid-cols-3 lg:gap-12"
      >
        <div className="flex flex-col gap-6">
          <h2 id="reviews-title" className="text-2xl font-semibold">
            Reviews
          </h2>
          {summary.review_count > 0 && (
            <>
              <p className="flex items-baseline gap-2">
                <span className="font-display text-4xl leading-none font-semibold tabular-nums">
                  {summary.average.toFixed(1)}
                </span>
                <span className="text-sm text-muted-foreground">
                  out of 5, from {count.format(summary.rating_count)}{" "}
                  {summary.rating_count === 1 ? "rating" : "ratings"}
                </span>
              </p>
              <RatingHistogram stars={summary.stars} />
            </>
          )}
        </div>
        <div className="lg:col-span-2">
          {summary.review_count > 0 ? (
            <Suspense fallback={<ReviewCardSkeleton />}>
              <ReviewSection product={product} />
            </Suspense>
          ) : (
            <EmptyState
              title="No reviews yet"
              description="Nobody has written about this product so far."
            />
          )}
        </div>
      </section>
    </div>
  );
}
