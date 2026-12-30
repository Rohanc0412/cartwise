import type { Metadata } from "next";
import { Suspense } from "react";

import { CheckoutSkeleton } from "./checkout-skeleton";
import { CheckoutView } from "./checkout-view";

export const metadata: Metadata = { title: "Checkout", robots: { index: false } };

export default function CheckoutPage() {
  return (
    // The step is in the address, which is not known when the page is built.
    <Suspense fallback={<CheckoutSkeleton />}>
      <CheckoutView />
    </Suspense>
  );
}
