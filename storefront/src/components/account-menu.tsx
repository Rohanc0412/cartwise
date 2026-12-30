"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ShopperAvatar } from "@/components/shopper-avatar";
import { SignInDialog } from "@/components/sign-in-dialog";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/toast";
import { becomeGuest } from "@/lib/cart-queries";
import { abandonCheckout } from "@/lib/checkout";
import { forgetCheckout } from "@/lib/checkout-store";
import { meQuery, SESSION_SCOPE, type Shopper, signOut } from "@/lib/session-queries";

type AccountPanelProps = {
  shopper: Shopper;
  onSwitch: () => void;
  onSignOut: () => void;
  signingOut?: boolean;
};

/** What the account menu shows when it is open. */
export function AccountPanel({ shopper, onSwitch, onSignOut, signingOut }: AccountPanelProps) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <ShopperAvatar name={shopper.display_name} />
        <div className="min-w-0">
          <p className="text-sm font-medium">{shopper.display_name}</p>
          <p className="text-xs text-muted-foreground">Sample shopper</p>
        </div>
      </div>
      {shopper.top_categories.length > 0 && (
        <div className="text-sm">
          <p className="text-muted-foreground">Reviews most in</p>
          <ul>
            {shopper.top_categories.map((category) => (
              <li key={category}>{category}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-2">
        <Button variant="outline" onClick={onSwitch}>
          Switch shopper
        </Button>
        <Button variant="ghost" onClick={onSignOut} loading={signingOut}>
          Sign out
        </Button>
      </div>
    </div>
  );
}

/** In the header: a button to sign in, or the menu of the shopper who is signed in. */
export function AccountMenu() {
  const client = useQueryClient();
  const me = useQuery(meQuery);
  const [menuOpen, setMenuOpen] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  // Signing in or out replaces the button, so this is whichever is there.
  const button = useRef<HTMLButtonElement>(null);
  const returnFocus = () => button.current?.focus();

  const leaving = useMutation({
    scope: SESSION_SCOPE,
    networkMode: "always",
    mutationFn: async () => {
      // Only this session can give the stock back.
      await abandonCheckout();
      await client.cancelQueries({ queryKey: meQuery.queryKey });
      await signOut();
    },
    onSuccess: () => {
      setMenuOpen(false);
      forgetCheckout();
      becomeGuest(client);
      toast("You're signed out");
    },
    onError: () => {
      toast.error("You're still signed in", { description: "Signing out didn't work. Try again." });
    },
  });

  if (me.isPending) return <Skeleton className="h-10 w-18" />;

  // Without an answer the visitor is shown as a guest; the dialog then tells what is wrong.
  const shopper = me.data?.shopper ?? null;
  return (
    <>
      {shopper ? (
        <Popover open={menuOpen} onOpenChange={setMenuOpen}>
          <PopoverTrigger asChild>
            <Button
              ref={button}
              variant="ghost"
              size="icon"
              className="rounded-full"
              aria-label={`Account of ${shopper.display_name}`}
            >
              <ShopperAvatar name={shopper.display_name} className="size-8 text-xs" />
            </Button>
          </PopoverTrigger>
          <PopoverContent
            aria-label="Account"
            align="end"
            className="w-72"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              if (!dialogOpen) returnFocus();
            }}
          >
            <AccountPanel
              shopper={shopper}
              signingOut={leaving.isPending}
              onSignOut={() => leaving.mutate()}
              onSwitch={() => {
                setMenuOpen(false);
                setDialogOpen(true);
              }}
            />
          </PopoverContent>
        </Popover>
      ) : (
        <Button ref={button} variant="ghost" className="px-3" onClick={() => setDialogOpen(true)}>
          Sign in
        </Button>
      )}
      <SignInDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        currentId={shopper?.id}
        returnFocus={returnFocus}
      />
    </>
  );
}
