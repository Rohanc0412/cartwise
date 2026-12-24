import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

type EmptyStateProps = {
  title: string;
  description: string;
  icon?: LucideIcon;
  iconClassName?: string;
  /** What to do next: a Button or a link. */
  action?: ReactNode;
  className?: string;
};

export function EmptyState({
  title,
  description,
  icon: Icon,
  iconClassName,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-start gap-4 rounded-lg bg-muted p-6 sm:p-8", className)}>
      {Icon && <Icon aria-hidden className={cn("size-6 text-muted-foreground", iconClassName)} />}
      <div className="flex max-w-prose flex-col gap-1">
        <p className="font-display text-xl font-semibold text-balance">{title}</p>
        <p className="text-muted-foreground">{description}</p>
      </div>
      {action}
    </div>
  );
}
