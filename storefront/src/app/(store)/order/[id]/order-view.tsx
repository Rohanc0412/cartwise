"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, PackageSearchIcon, TriangleAlertIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { OrderItems } from "@/components/order-items";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cartQuery } from "@/lib/cart-queries";
import { type OrderRecord, useCheckoutState } from "@/lib/checkout-store";
import { type Order, orderQuery } from "@/lib/order-queries";

const day = new Intl.DateTimeFormat("en-US", { dateStyle: "long", timeStyle: "short" });

export function OrderSkeleton() {
  return (
    <div role="status" className="flex flex-col gap-6">
      <span className="sr-only">Loading your order</span>
      <Skeleton className="h-10 w-80 max-w-full" />
      <Skeleton variant="text" className="w-64 max-w-full" />
      <Skeleton className="h-64 max-w-2xl rounded-lg" />
    </div>
  );
}

export function OrderView({ id }: { id: string }) {
  const state = useCheckoutState();
  const { data, isError, isFetching, refetch } = useQuery(orderQuery(id));
  if (!state) return <OrderSkeleton />;
  const record = state.orders.find(({ order }) => order.order_id === id);
  // Until the order has loaded, the answer to the payment stands in for it. Null: no such order.
  const order = data === undefined && record ? toOrder(record) : data;
  if (order) return <Confirmation order={order} />;
  if (order === undefined && !isError) return <OrderSkeleton />;
  return (
    <div className="flex flex-col gap-8">
      <h1 className="text-4xl leading-tight font-medium">Your order</h1>
      {isError ? (
        <ErrorState
          title="Your order didn't load"
          retrying={isFetching}
          onRetry={() => void refetch()}
        />
      ) : (
        <EmptyState
          icon={PackageSearchIcon}
          title="We can't show this order here"
          description="An order can only be seen in the browser where it was placed, until you sign out there or your visit expires."
          action={
            <Button asChild variant="outline">
              <Link href="/">Go to the home page</Link>
            </Button>
          }
        />
      )}
    </div>
  );
}

const toOrder = ({ order, address, images }: OrderRecord): Order => ({
  ...order,
  items: order.items.map((item) => ({ ...item, image_url: images[item.product_id] ?? null })),
  shipping_address: address,
});

function Confirmation({ order }: { order: Order }) {
  const client = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
    // The server has taken the bought items out of the cart.
    void client.invalidateQueries({ queryKey: cartQuery.queryKey });
  }, [client]);

  const { name, line1, line2, city, region, postal_code } = order.shipping_address;
  const images = Object.fromEntries(order.items.map((item) => [item.product_id, item.image_url]));
  const failed = order.status === "payment_failed";
  const steps = failed
    ? [
        {
          title: "We look into the payment",
          text: "You are not charged, and your items don't ship until this is solved.",
        },
      ]
    : [
    {
      title: "We pack your items",
      text: "They are set aside for you, so nobody else can buy them.",
    },
    {
      title: "We ship them to you",
      text: `${name}, ${line1}${line2 ? `, ${line2}` : ""}, ${city}, ${region} ${postal_code}`,
    },
  ];

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-3">
        {failed ? (
          <TriangleAlertIcon aria-hidden className="size-8 text-destructive" />
        ) : (
          <CircleCheckIcon aria-hidden className="size-8 text-success" />
        )}
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-4xl leading-tight font-medium outline-none"
        >
          {failed
            ? "The payment for your order didn't go through"
            : "Thank you, your order is placed"}
        </h1>
        <dl className="flex flex-col gap-1 text-sm sm:flex-row sm:gap-8">
          <div className="flex flex-wrap gap-x-2">
            <dt className="text-muted-foreground">Order number</dt>
            <dd className="font-medium wrap-anywhere">{order.order_id}</dd>
          </div>
          <div className="flex flex-wrap gap-x-2">
            <dt className="text-muted-foreground">Placed</dt>
            <dd>{day.format(new Date(order.created_at))}</dd>
          </div>
        </dl>
      </div>

      <div className="grid items-start gap-8 lg:grid-cols-3 lg:gap-12">
        <section
          aria-labelledby="items-title"
          className="flex flex-col gap-4 rounded-lg bg-muted p-6 lg:col-span-2"
        >
          <h2 id="items-title" className="text-xl font-semibold">
            What you bought
          </h2>
          <OrderItems items={order.items} total={order.total} images={images} />
        </section>
        <section aria-labelledby="next-title" className="flex flex-col gap-4">
          <h2 id="next-title" className="text-xl font-semibold">
            What happens next
          </h2>
          <ol className="flex flex-col gap-4 text-sm">
            {steps.map(({ title, text }, index) => (
              <li key={title} className="flex gap-3">
                <span
                  aria-hidden
                  className="flex size-6 shrink-0 items-center justify-center rounded-full border border-input text-xs font-medium tabular-nums"
                >
                  {index + 1}
                </span>
                <div className="flex min-w-0 flex-col gap-1 pt-0.5 wrap-anywhere">
                  <p className="font-medium">{title}</p>
                  <p className="text-muted-foreground">{text}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="border-t pt-4 text-sm text-muted-foreground">
            This store is a demo, so no card is charged, no email is sent and nothing really ships.
          </p>
          <Button asChild variant="outline" className="self-start">
            <Link href="/">Keep shopping</Link>
          </Button>
        </section>
      </div>
    </div>
  );
}
