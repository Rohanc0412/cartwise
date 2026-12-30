"use client";

import { CircleCheckIcon, InfoIcon, OctagonXIcon, TriangleAlertIcon } from "lucide-react";
import type { CSSProperties } from "react";
import { Toaster as Sonner, type ToasterProps } from "sonner";

export { toast } from "sonner";

// Sonner reads its colors from these variables, so it needs no theme of its own.
const style = {
  "--normal-bg": "var(--popover)",
  "--normal-text": "var(--popover-foreground)",
  "--normal-border": "var(--border)",
  "--border-radius": "var(--radius-md)",
} as CSSProperties;

/**
 * Shows the messages of `toast()`. The root layout has the main one. An open sheet keeps the focus
 * inside, so one with buttons in its messages needs its own: give it an id, and pass that to
 * `toast()` as toasterId, and a containerAriaLabel of its own.
 */
export function Toaster(
  props: Pick<ToasterProps, "id" | "position" | "offset" | "mobileOffset" | "containerAriaLabel">,
) {
  return (
    <Sonner
      {...props}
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
          description: "text-muted-foreground! line-clamp-2",
          actionButton: "bg-primary! text-primary-foreground! h-8! px-3! focus-ring",
        },
      }}
    />
  );
}
