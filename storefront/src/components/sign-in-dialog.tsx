"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UsersIcon } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { ShopperList, ShopperListSkeleton } from "@/components/shopper-list";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cartQuery } from "@/lib/cart-queries";
import { reloadOrders } from "@/lib/order-queries";
import { meQuery, sampleShoppersQuery, SESSION_SCOPE, signIn } from "@/lib/session-queries";

type SignInDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  currentId?: string;
  /** Puts the focus back after closing: the button that opened the dialog may be gone by then. */
  returnFocus: () => void;
};

export function SignInDialog({ open, onOpenChange, currentId, returnFocus }: SignInDialogProps) {
  const client = useQueryClient();
  const shoppers = useQuery({ ...sampleShoppersQuery, enabled: open });
  const choice = useMutation({
    scope: SESSION_SCOPE,
    networkMode: "always",
    mutationFn: async (shopperId: string) => {
      // An answer that belongs to the old session must not arrive after the sign-in. This cancels
      // the cart and the orders too, because their keys are below this one.
      await client.cancelQueries({ queryKey: meQuery.queryKey });
      return signIn(shopperId);
    },
    onSuccess: (me) => {
      client.setQueryData(meQuery.queryKey, me);
      void client.invalidateQueries({ queryKey: cartQuery.queryKey });
      void reloadOrders(client);
      onOpenChange(false);
    },
    // The shoppers change when the catalog is loaded again.
    onError: () => client.invalidateQueries({ queryKey: sampleShoppersQuery.queryKey }),
  });

  function changeOpen(next: boolean) {
    if (!next) choice.reset();
    onOpenChange(next);
  }

  let content;
  if (shoppers.isPending) {
    content = <ShopperListSkeleton />;
  } else if (!shoppers.data) {
    content = (
      <ErrorState
        title="Shoppers didn't load"
        retrying={shoppers.isFetching}
        onRetry={() => void shoppers.refetch()}
      />
    );
  } else if (shoppers.data.length === 0) {
    content = (
      <EmptyState
        icon={UsersIcon}
        title="No shoppers yet"
        description="They appear here when the store has products with reviews."
      />
    );
  } else {
    content = (
      <ShopperList
        shoppers={shoppers.data}
        currentId={currentId}
        choosingId={choice.isPending ? choice.variables : undefined}
        onChoose={({ id }) => choice.mutate(id)}
      />
    );
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogContent
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <DialogHeader>
          <DialogTitle>Sign in as a sample shopper</DialogTitle>
          <DialogDescription>
            No password needed. The names are made up; the reviews behind them are real.
          </DialogDescription>
        </DialogHeader>
        {choice.isError && (
          <p role="alert" className="text-sm text-destructive">
            The sign-in didn&apos;t work. Choose a shopper to try again.
          </p>
        )}
        {content}
      </DialogContent>
    </Dialog>
  );
}
