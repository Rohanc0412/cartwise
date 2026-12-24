"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDownIcon, ChevronRightIcon, MenuIcon } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";

import { ErrorState } from "@/components/error-state";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { categoryHref, type CategoryNode, listedCategories } from "@/lib/categories";
import { CATEGORY_CACHE_SECONDS, fetchCategories } from "@/lib/catalog-queries";
import { cn } from "@/lib/utils";

const count = new Intl.NumberFormat("en-US");
const COLUMNS = [0, 1, 2];
const LINK = "rounded-sm underline-offset-4 focus-ring hover:underline";

function useCategories(parentId?: number, initialData?: CategoryNode[]) {
  return useQuery({
    queryKey: ["categories", parentId ?? "top"],
    queryFn: ({ signal }) => fetchCategories(parentId, signal),
    staleTime: CATEGORY_CACHE_SECONDS * 1000,
    initialData,
  });
}

function MenuSkeleton() {
  return (
    <div className="flex flex-col gap-3 py-2">
      <Skeleton variant="text" className="w-3/4" />
      <Skeleton variant="text" className="w-1/2" />
      <Skeleton variant="text" className="w-2/3" />
    </div>
  );
}

type RowProps = {
  category: CategoryNode;
  /** Runs when the shopper follows a link, to close the menu. */
  onNavigate: () => void;
  defaultOpen?: boolean;
};

/** A link to the category, and an arrow that opens the categories below it. */
function CategoryRow({ category, onNavigate, defaultOpen = false }: RowProps) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <li>
      <div className="flex min-h-10 items-center justify-between gap-1">
        <Link
          href={categoryHref(category)}
          onClick={onNavigate}
          className={cn(LINK, "flex-1 py-2 text-sm leading-5 wrap-anywhere")}
        >
          {category.name}
        </Link>
        {category.has_children && (
          <Button
            variant="ghost"
            size="icon"
            aria-expanded={open}
            aria-controls={open ? id : undefined}
            aria-label={`Categories in ${category.name}`}
            onClick={() => setOpen(!open)}
          >
            <ChevronDownIcon
              aria-hidden
              className={cn("text-muted-foreground transition-transform", open && "rotate-180")}
            />
          </Button>
        )}
      </div>
      {open && (
        <div id={id} className="border-l pl-3">
          {category.children.length > 0 ? (
            <CategoryList categories={category.children} onNavigate={onNavigate} />
          ) : (
            <CategoryBranch parentId={category.id} onNavigate={onNavigate} />
          )}
        </div>
      )}
    </li>
  );
}

function CategoryList({
  categories,
  onNavigate,
}: {
  categories: CategoryNode[];
  onNavigate: () => void;
}) {
  return (
    <ul>
      {listedCategories(categories).map((category) => (
        <CategoryRow key={category.id} category={category} onNavigate={onNavigate} />
      ))}
    </ul>
  );
}

/** A deeper level; it is on the page, and so loaded, only while its parent is open. */
function CategoryBranch({ parentId, onNavigate }: { parentId: number; onNavigate: () => void }) {
  const { data, isPending, isFetching, refetch } = useCategories(parentId);
  if (isPending) return <MenuSkeleton />;
  if (!data) return <MenuError retrying={isFetching} onRetry={() => void refetch()} />;
  if (listedCategories(data).length === 0) {
    return <p className="py-2 text-sm text-muted-foreground">No bigger categories in here.</p>;
  }
  return <CategoryList categories={data} onNavigate={onNavigate} />;
}

function MenuError(props: { retrying: boolean; onRetry: () => void }) {
  return <ErrorState title="Categories didn't load" {...props} />;
}

/** The wide menu: top categories on the left, those below the chosen one on the right. */
function MegaMenu({ categories, onNavigate }: { categories: CategoryNode[]; onNavigate: () => void }) {
  const top = listedCategories(categories);
  const [chosenId, setChosenId] = useState(top[0]?.id);
  const chosen = top.find(({ id }) => id === chosenId) ?? top[0];
  if (!chosen) return <p className="text-sm">There are no categories yet.</p>;
  const below = listedCategories(chosen.children);
  const columnLength = Math.ceil(below.length / COLUMNS.length);
  return (
    <nav aria-label="Categories" className="grid grid-cols-4 gap-8">
      <ul className="flex flex-col gap-1 border-r pr-4">
        {top.map((category) => (
          <li key={category.id}>
            <button
              type="button"
              aria-pressed={category === chosen}
              onClick={() => setChosenId(category.id)}
              className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm leading-5 transition-colors focus-ring hover:bg-accent aria-pressed:bg-accent aria-pressed:font-medium"
            >
              {category.name}
              <ChevronRightIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
            </button>
          </li>
        ))}
      </ul>
      <div className="col-span-3 flex flex-col gap-3">
        <Link
          href={categoryHref(chosen)}
          onClick={onNavigate}
          className={cn(LINK, "self-start text-sm font-medium text-primary")}
        >
          All {count.format(chosen.product_count)} products in {chosen.name}
        </Link>
        {/* Separate columns, so a branch that opens moves only what is below it. */}
        <div key={chosen.id} className="grid grid-cols-3 items-start gap-x-6">
          {COLUMNS.map((column) => (
            <CategoryList
              key={column}
              categories={below.slice(column * columnLength, (column + 1) * columnLength)}
              onNavigate={onNavigate}
            />
          ))}
        </div>
      </div>
    </nav>
  );
}

/** Opens as a panel on wide screens and as a sheet on small ones. */
export function CategoryMenu({ categories }: { categories?: CategoryNode[] }) {
  const [panelOpen, setPanelOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  // The server normally sends the categories; if that failed, the browser tries again.
  const { data, isPending, isFetching, refetch } = useCategories(undefined, categories);

  const fallback = isPending ? (
    <MenuSkeleton />
  ) : (
    <MenuError retrying={isFetching} onRetry={() => void refetch()} />
  );

  return (
    <>
      <Popover open={panelOpen} onOpenChange={setPanelOpen}>
        <PopoverTrigger asChild>
          <Button variant="ghost" className="hidden lg:inline-flex">
            Categories
            <ChevronDownIcon aria-hidden />
          </Button>
        </PopoverTrigger>
        <PopoverContent aria-label="Categories" sideOffset={16} className="w-6xl">
          {data ? <MegaMenu categories={data} onNavigate={() => setPanelOpen(false)} /> : fallback}
        </PopoverContent>
      </Popover>

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetTrigger asChild>
          <Button variant="ghost" size="icon" className="-ml-2 lg:hidden [&_svg]:size-5" aria-label="Menu">
            <MenuIcon aria-hidden />
          </Button>
        </SheetTrigger>
        <SheetContent side="left">
          <SheetHeader>
            <SheetTitle>Categories</SheetTitle>
            <SheetDescription className="sr-only">
              Choose a category, or open one to see what is in it.
            </SheetDescription>
          </SheetHeader>
          <SheetBody>
            {data ? (
              <nav aria-label="Categories">
                <ul>
                  {listedCategories(data).map((category, index) => (
                    <CategoryRow
                      key={category.id}
                      category={category}
                      onNavigate={() => setSheetOpen(false)}
                      defaultOpen={index === 0}
                    />
                  ))}
                </ul>
              </nav>
            ) : (
              fallback
            )}
          </SheetBody>
          <SheetFooter className="flex-row items-center justify-between sm:hidden">
            <span className="text-sm">Theme</span>
            <ThemeToggle />
          </SheetFooter>
        </SheetContent>
      </Sheet>
    </>
  );
}
