import { CircleAlertIcon, InfoIcon, TriangleAlertIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

const VARIANTS = {
  info: { Icon: InfoIcon, box: "bg-muted", icon: "text-primary" },
  warning: { Icon: CircleAlertIcon, box: "bg-warning-soft", icon: "text-warning" },
  destructive: { Icon: TriangleAlertIcon, box: "bg-destructive-soft", icon: "text-destructive" },
};

type NoticeProps = {
  variant?: keyof typeof VARIANTS;
  title: string;
  children?: ReactNode;
  /** What to do about it: a Button. */
  action?: ReactNode;
  className?: string;
};

/** Something the shopper has to know, next to what it is about. Screen readers read it at once. */
export function Notice({ variant = "info", title, children, action, className }: NoticeProps) {
  const { Icon, box, icon } = VARIANTS[variant];
  return (
    <div
      role={variant === "destructive" ? "alert" : "status"}
      className={cn("flex gap-3 rounded-md p-4 text-sm", box, className)}
    >
      <Icon aria-hidden className={cn("size-5 shrink-0", icon)} />
      <div className="flex min-w-0 flex-1 flex-col items-start gap-3">
        <div className="flex flex-col gap-1 wrap-anywhere">
          <p className="font-medium">{title}</p>
          {children}
        </div>
        {action}
      </div>
    </div>
  );
}
