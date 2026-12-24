"use client";

import { usePathname, useRouter } from "next/navigation";
import { startTransition, useOptimistic } from "react";

import { OptionSelect } from "@/components/option-select";
import { PRODUCT_SORTS, type ProductSort } from "@/lib/catalog-queries";

/** Keeps the sort in the URL, so a link or the back button brings it back. */
export function SortSelect({ sort }: { sort: ProductSort }) {
  const router = useRouter();
  const pathname = usePathname();
  // Shows the choice at once, while the server still sorts.
  const [shown, setShown] = useOptimistic(sort);
  return (
    <OptionSelect
      label="Sort by"
      value={shown}
      options={PRODUCT_SORTS}
      onValueChange={(next) =>
        startTransition(() => {
          setShown(next);
          router.push(next === "popularity" ? pathname : `${pathname}?sort=${next}`, {
            scroll: false,
          });
        })
      }
    />
  );
}
