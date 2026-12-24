"use client";

import { ErrorState } from "@/components/error-state";

export default function CategoryError({ retry }: { retry: () => void }) {
  return <ErrorState title="This category didn't load" onRetry={retry} />;
}
