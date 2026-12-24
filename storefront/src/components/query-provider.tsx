"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { ApiError } from "@/lib/api/client";

/** Lets client components load data with TanStack Query. */
export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // The catalog changes only when it is loaded again.
            staleTime: Infinity,
            // A second try doesn't help when the API refused the request.
            retry: (failures, error) =>
              failures < 1 && !(error instanceof ApiError && (error.status ?? 500) < 500),
          },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
