"use client";

import { ErrorState } from "@/components/error-state";

export default function HomeError({ retry }: { retry: () => void }) {
  return <ErrorState title="The home page didn't load" onRetry={retry} />;
}
