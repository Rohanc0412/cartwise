"use client";

import { PackageXIcon, ShoppingCartIcon } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ApiError } from "@/lib/api/client";
import type { Cart, CartItem } from "@/lib/cart";
import { shortItemsOf } from "@/lib/checkout";

type Short = { item: CartItem; available: number };

/** Why there is no hold. */
export type Problem =
  | { kind: "empty" }
  | { kind: "stock"; short: Short[] }
  | { kind: "limit"; message: string }
  | { kind: "error"; message?: string };

/** Turns a failed start into something to show. The cart has the titles of the short items. */
export function toProblem(error: unknown, cart: Cart | undefined): Problem {
  const code = error instanceof ApiError ? error.code : null;
  if (code === "cart_empty") return { kind: "empty" };
  const items = cart ? [...cart.items, ...cart.sold_out_items] : [];
  const short = shortItemsOf(error).flatMap(({ product_id, available }) => {
    const item = items.find((candidate) => candidate.product_id === product_id);
    return item ? [{ item, available }] : [];
  });
  if (code === "out_of_stock" && short.length > 0) return { kind: "stock", short };
  if (code === "quantity_limit") return { kind: "limit", message: `${(error as Error).message}.` };
  if (code === "rate_limited") return { kind: "error", message: `${(error as Error).message}.` };
  return { kind: "error" };
}

type ProblemViewProps = {
  problem: Problem;
  busy: boolean;
  /** The newest order of this tab, for a shopper who comes back after paying. */
  lastOrderId?: string;
  onRetry: () => void;
  /** Lowers or removes the short items, then starts again. */
  onFix: (short: Short[]) => void;
};

const toCart = (
  <Button asChild variant="outline">
    <Link href="/cart">Go to your cart</Link>
  </Button>
);

/** Takes the place of the whole checkout. */
export function ProblemView({ problem, busy, lastOrderId, onRetry, onFix }: ProblemViewProps) {
  switch (problem.kind) {
    case "empty":
      return (
        <EmptyState
          icon={ShoppingCartIcon}
          title="There is nothing to check out"
          description={
            lastOrderId
              ? "Your cart is empty, because your last order went through."
              : "Your cart is empty. Add a product, then come back."
          }
          action={
            <Button asChild>
              {lastOrderId ? (
                <Link href={`/order/${lastOrderId}`}>See your last order</Link>
              ) : (
                <Link href="/">Find something to buy</Link>
              )}
            </Button>
          }
        />
      );
    case "limit":
      return (
        <EmptyState
          icon={PackageXIcon}
          title="Your cart has too many of one product"
          description={problem.message}
          action={toCart}
        />
      );
    case "error":
      return (
        <ErrorState
          title="Your items aren't on hold yet"
          description={problem.message}
          onRetry={onRetry}
          retrying={busy}
        />
      );
    case "stock":
      return <StockProblem short={problem.short} busy={busy} onFix={onFix} />;
  }
}

function StockProblem({ short, busy, onFix }: Pick<ProblemViewProps, "busy" | "onFix"> & { short: Short[] }) {
  const gone = short.every(({ available }) => available <= 0);
  return (
    <div role="alert" className="flex max-w-2xl flex-col items-start gap-6 rounded-lg bg-muted p-6 sm:p-8">
      <PackageXIcon aria-hidden className="size-6 text-destructive" />
      <div className="flex flex-col gap-1">
        <h2 className="text-xl font-semibold">
          {gone ? "Sold out while you were shopping" : "There isn't enough left"}
        </h2>
        <p className="text-muted-foreground">
          Nothing is on hold and you are not charged. Your other items are still in your cart.
        </p>
      </div>
      <ul className="w-full divide-y divide-input border-y border-input">
        {short.map(({ item, available }) => (
          <li
            key={item.product_id}
            className="flex flex-col gap-1 py-3 text-sm sm:flex-row sm:justify-between sm:gap-6"
          >
            <span className="line-clamp-2 leading-5">{item.title}</span>
            <span className="shrink-0 font-medium text-destructive">
              {available <= 0 ? "Sold out" : `Only ${available} left, you want ${item.quantity}`}
            </span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => onFix(short)} loading={busy}>
          {gone ? "Remove and continue" : "Take what is left and continue"}
        </Button>
        {toCart}
      </div>
    </div>
  );
}

type HoldEndedDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  reserving: boolean;
  failed: boolean;
  onReserve: () => void;
};

export function HoldEndedDialog({
  open,
  onOpenChange,
  reserving,
  failed,
  onReserve,
}: HoldEndedDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Your items are no longer on hold</DialogTitle>
          <DialogDescription>
            You are not charged. Reserve them again to go on: what you filled in is still here, but
            prices and stock may have changed.
          </DialogDescription>
        </DialogHeader>
        {failed && (
          <p role="alert" className="text-sm text-destructive">
            That didn&apos;t work. Check your connection and try again.
          </p>
        )}
        <DialogFooter>
          <Button asChild variant="outline">
            <Link href="/cart">Back to cart</Link>
          </Button>
          <Button onClick={onReserve} loading={reserving}>
            Reserve again
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
