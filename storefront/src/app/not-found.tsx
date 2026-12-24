import type { Metadata } from "next";

import { NotFoundState } from "@/components/not-found-state";
import { StoreFrame } from "@/components/store-frame";

export const metadata: Metadata = { title: "Page not found" };

/** For addresses that no page has. */
export default function NotFound() {
  return (
    <StoreFrame>
      <NotFoundState
        title="We can't find that page"
        description="The address may have a typo, or the page is not open yet. Start again from the home page, or look through the categories."
      />
    </StoreFrame>
  );
}
