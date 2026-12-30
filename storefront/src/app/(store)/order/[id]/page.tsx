import type { Metadata } from "next";
import { Suspense } from "react";

import { OrderSkeleton, OrderView } from "./order-view";

export const metadata: Metadata = { title: "Your order", robots: { index: false } };

async function Order({ params }: PageProps<"/order/[id]">) {
  return <OrderView id={(await params).id} />;
}

export default function OrderPage(props: PageProps<"/order/[id]">) {
  return (
    <Suspense fallback={<OrderSkeleton />}>
      <Order {...props} />
    </Suspense>
  );
}
