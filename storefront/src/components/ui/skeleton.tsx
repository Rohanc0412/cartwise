import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

const skeletonVariants = cva("animate-pulse bg-muted", {
  variants: {
    variant: {
      /** Any size: give it a height and a width. */
      block: "rounded-sm",
      /** One line of text-sm; the space around the bar is part of the line. */
      text: "my-1 h-3 w-full rounded-sm",
      photo: "aspect-product w-full rounded-md",
      control: "h-10 w-full rounded-md",
    },
  },
  defaultVariants: { variant: "block" },
});

export function Skeleton({
  className,
  variant,
  ...props
}: ComponentProps<"div"> & VariantProps<typeof skeletonVariants>) {
  return <div aria-hidden className={cn(skeletonVariants({ variant }), className)} {...props} />;
}
