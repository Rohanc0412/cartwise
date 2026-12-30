import type { ReactNode } from "react";

import { CartProvider } from "@/components/cart-provider";
import { CommandPalette } from "@/components/command-palette";
import { QueryProvider } from "@/components/query-provider";
import { SiteHeader } from "@/components/site-header";

/** What every page of the store has around it. */
export function StoreFrame({ children }: { children: ReactNode }) {
  return (
    <QueryProvider>
      <CartProvider>
        <a
          href="#main"
          className="sr-only z-50 rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground focus-ring focus:not-sr-only focus:absolute focus:top-3 focus:left-4"
        >
          Skip to content
        </a>
        <SiteHeader />
        <main
          id="main"
          tabIndex={-1}
          className="mx-auto w-full max-w-page flex-1 px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8"
        >
          {children}
        </main>
        <footer className="mt-10 border-t">
          <div className="mx-auto flex w-full max-w-page flex-col gap-1 px-4 py-8 text-sm text-muted-foreground sm:px-6 lg:px-8">
            <p className="font-display text-base font-semibold text-foreground">Cartwise</p>
            <p>
              A demo store: nothing here can be bought. Products and reviews come from the Amazon
              Reviews 2023 dataset.
            </p>
          </div>
        </footer>
        <CommandPalette />
      </CartProvider>
    </QueryProvider>
  );
}
