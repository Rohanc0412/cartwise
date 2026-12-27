import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(
        // 16 px text on phones: below that, iOS zooms in on focus. Chrome adds a blue button to
        // search inputs, which looks foreign and next to a close button is confusing.
        "[&::-webkit-search-cancel-button]:hidden h-10 w-full min-w-0 rounded-md border border-input bg-card px-3 text-base transition-colors focus-ring placeholder:text-muted-foreground hover:border-foreground disabled:cursor-not-allowed disabled:border-border disabled:bg-muted disabled:text-muted-foreground aria-invalid:border-destructive md:text-sm",
        className,
      )}
      {...props}
    />
  );
}
