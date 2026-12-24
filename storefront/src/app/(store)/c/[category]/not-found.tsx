import type { Metadata } from "next";

import { NotFoundState } from "@/components/not-found-state";

export const metadata: Metadata = { title: "Category not found" };

export default function CategoryNotFound() {
  return (
    <NotFoundState
      title="We don't have that category"
      description="It may have been renamed or removed. The menu at the top lists every category."
    />
  );
}
