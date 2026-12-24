"use client";

import { ErrorState } from "@/components/error-state";

export default function ProductError({ retry }: { retry: () => void }) {
  return <ErrorState title="This product didn't load" onRetry={retry} />;
}
