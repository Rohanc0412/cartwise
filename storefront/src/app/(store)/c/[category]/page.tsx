import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import { Suspense } from "react";

import { Breadcrumb } from "@/components/breadcrumb";
import { getCategoryPath } from "@/lib/catalog";
import { categoryHref, withQuery } from "@/lib/categories";
import { fetchProducts, parseProductSort, type ProductSort } from "@/lib/catalog-queries";

import { CategorySkeleton } from "./category-skeleton";
import { ProductGridSkeleton } from "./product-grid";
import { ProductList } from "./product-list";
import { SortSelect } from "./sort-select";

const count = new Intl.NumberFormat("en-US");

/** The page waits for its metadata, which decides the status. Without this, next dev reports that. */
export const instant = false;

export async function generateMetadata({
  params,
  searchParams,
}: PageProps<"/c/[category]">): Promise<Metadata> {
  const { category: segment } = await params;
  // On an error the page shows its error state; the title is then that of the store.
  const path = await getCategoryPath(segment).catch(() => undefined);
  if (path === undefined) return {};
  const category = path?.at(-1);
  // Both run before the response starts, so its status is 404 or 308.
  if (!category) notFound();
  const href = categoryHref(category);
  if (href !== `/c/${segment}`) permanentRedirect(withQuery(href, await searchParams));
  const description = `Compare prices and reviews of ${count.format(category.product_count)} products in ${category.name}.`;
  return {
    title: category.name,
    description,
    openGraph: { title: category.name, description, siteName: "Cartwise", type: "website" },
  };
}

async function Products(props: { categoryId: number; sort: ProductSort; total: number }) {
  return <ProductList {...props} firstPage={await fetchProducts(props)} />;
}

/**
 * The skeleton is here and not in loading.tsx: a boundary around the whole page would also hold the
 * 404 and the 308 of generateMetadata, and the response would start with status 200.
 */
export default function CategoryPage(props: PageProps<"/c/[category]">) {
  return (
    <Suspense fallback={<CategorySkeleton />}>
      <Category {...props} />
    </Suspense>
  );
}

/** generateMetadata has already sent a wrong or missing slug to the correct address. */
async function Category({ params, searchParams }: PageProps<"/c/[category]">) {
  const path = await getCategoryPath((await params).category);
  const category = path?.at(-1);
  if (!path || !category) notFound();
  const sort = parseProductSort((await searchParams).sort);
  const total = category.product_count;

  return (
    <div className="flex flex-col gap-6">
      <Breadcrumb
        items={[
          { label: "Home", href: "/" },
          ...path.slice(0, -1).map((above) => ({ label: above.name, href: categoryHref(above) })),
          { label: category.name },
        ]}
      />
      <h1 className="text-4xl leading-tight font-medium">{category.name}</h1>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <p className="text-sm text-muted-foreground tabular-nums">
          {count.format(total)} {total === 1 ? "product" : "products"}
        </p>
        <div className="w-48 sm:w-auto">
          <SortSelect sort={sort} />
        </div>
      </div>
      <section aria-labelledby="products-title">
        <h2 id="products-title" className="sr-only">
          Products
        </h2>
        {/* The key brings the skeleton back for every new sort. */}
        <Suspense key={sort} fallback={<ProductGridSkeleton />}>
          <Products categoryId={category.id} sort={sort} total={total} />
        </Suspense>
      </section>
    </div>
  );
}
