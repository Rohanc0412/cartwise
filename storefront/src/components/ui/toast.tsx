"use client";

import { CircleCheckIcon, InfoIcon, OctagonXIcon, TriangleAlertIcon } from "lucide-react";
import type { CSSProperties } from "react";
import { Toaster as Sonner } from "sonner";

export { toast } from "sonner";

// Sonner reads its colors from these variables, so it needs no theme of its own.
const style = {
  "--normal-bg": "var(--popover)",
  "--normal-text": "var(--popover-foreground)",
  "--normal-border": "var(--border)",
  "--border-radius": "var(--radius-md)",
} as CSSProperties;

/** Shows the messages of `toast()`; the root layout has the only one. */
export function Toaster() {
  return (
    <Sonner
      style={style}
      icons={{
        success: <CircleCheckIcon className="size-5 text-success" />,
        info: <InfoIcon className="size-5 text-primary" />,
        warning: <TriangleAlertIcon className="size-5 text-warning" />,
        error: <OctagonXIcon className="size-5 text-destructive" />,
      }}
      toastOptions={{
        classNames: {
          toast: "font-sans! text-sm! duration-200!",
          description: "text-muted-foreground!",
          actionButton: "bg-primary! text-primary-foreground! h-8! px-3! focus-ring",
        },
      }}
    />
  );
}
