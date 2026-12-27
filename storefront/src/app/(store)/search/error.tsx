"use client";

import { ErrorState } from "@/components/error-state";

export default function SearchError({ retry }: { retry: () => void }) {
  return <ErrorState title="The search didn't load" onRetry={retry} />;
}
