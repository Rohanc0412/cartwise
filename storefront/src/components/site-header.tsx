import { SearchIcon, ShoppingCartIcon } from "lucide-react";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { CategoryMenu } from "@/components/category-menu";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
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

function SearchForm() {
  // The results page arrives with step W2.8.
  return (
    <form
      action="/search"
      role="search"
      className="order-last flex w-full gap-2 lg:order-none lg:w-auto lg:flex-1"
    >
      <Input
        type="search"
        name="q"
        required
        aria-label="Search products"
        placeholder="Search products"
      />
      <Button type="submit" variant="secondary" size="icon" aria-label="Search">
        <SearchIcon aria-hidden />
      </Button>
    </form>
  );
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
        <SearchForm />
        <div className="order-2 ml-auto flex items-center gap-2 lg:order-none lg:ml-0">
          <div className="hidden sm:block">
            <ThemeToggle />
          </div>
          <Button asChild variant="ghost" size="icon" className="relative [&_svg]:size-5">
            {/* The page and the real count arrive with the cart, in step W3.7. */}
            <Link href="/cart" prefetch={false} aria-label="Cart, 0 items">
              <ShoppingCartIcon aria-hidden />
              <span
                aria-hidden
                className="absolute top-1 right-0.5 flex size-4 items-center justify-center rounded-full bg-foreground text-xs leading-none text-background tabular-nums"
              >
                0
              </span>
            </Link>
          </Button>
        </div>
      </div>
    </header>
  );
}
