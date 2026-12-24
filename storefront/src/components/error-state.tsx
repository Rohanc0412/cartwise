import { TriangleAlertIcon } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

type ErrorStateProps = {
  /** What did not work: "Products didn't load". */
  title: string;
  description?: string;
  onRetry: () => void;
  /** True while the retry runs. */
  retrying?: boolean;
};

export function ErrorState({
  title,
  description = "The store didn't answer. Check your connection and try again.",
  onRetry,
  retrying,
}: ErrorStateProps) {
  return (
    <div role="alert">
      <EmptyState
        icon={TriangleAlertIcon}
        iconClassName="text-destructive"
        title={title}
        description={description}
        action={
          <Button variant="outline" onClick={onRetry} loading={retrying}>
            Try again
          </Button>
        }
      />
    </div>
  );
}
