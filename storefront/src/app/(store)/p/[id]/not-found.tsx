import type { Metadata } from "next";

import { NotFoundState } from "@/components/not-found-state";

export const metadata: Metadata = { title: "Product not found" };

export default function ProductNotFound() {
  return (
    <NotFoundState
      title="We don't have that product"
      description="It may have left the store, or the link has a typo. The menu at the top lists every category."
    />
  );
}
