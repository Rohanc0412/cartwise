import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { AccountMenu } from "@/components/account-menu";
import { CartButton } from "@/components/cart-button";
import { CategoryMenu } from "@/components/category-menu";
import { HeaderSearch } from "@/components/header-search";
import { SearchForm } from "@/components/search-form";
import { ThemeToggle } from "@/components/theme-toggle";
import { Skeleton } from "@/components/ui/skeleton";
import { getMenuCategories } from "@/lib/catalog";
import type { CategoryNode } from "@/lib/categories";

async function Categories() {
  // Leaves the menu out of the build, which has no API to ask.
  await connection();
  let categories: CategoryNode[] | undefined;
  try {
    categories = await getMenuCategories();
  } catch {
    // Every page has this header, so it must work without the API. The menu itself tries again.
  }
  return <CategoryMenu categories={categories} />;
}

export function SiteHeader() {
  return (
    <header className="border-b">
      <div className="mx-auto flex w-full max-w-page flex-wrap items-center gap-x-2 gap-y-3 px-4 py-3 sm:px-6 lg:gap-x-6 lg:px-8">
        <Link
          href="/"
          className="order-1 rounded-sm font-display text-xl font-bold focus-ring lg:order-none"
        >
          Cartwise
        </Link>
        <Suspense fallback={<Skeleton className="size-10 lg:w-32" />}>
          <Categories />
        </Suspense>
        {/* The address of a page with an id is not known when the header is built. */}
        <Suspense fallback={<SearchForm />}>
          <HeaderSearch />
        </Suspense>
        <div className="order-2 ml-auto flex items-center gap-2 lg:order-none lg:ml-0">
          <div className="hidden sm:block">
            <ThemeToggle />
          </div>
          <AccountMenu />
          <CartButton />
        </div>
      </div>
    </header>
  );
}
