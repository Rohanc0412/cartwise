import { CircleAlertIcon, CircleCheckIcon, CircleXIcon } from "lucide-react";

import type { components } from "@/lib/api/commerce-api";
import { cn } from "@/lib/utils";

const STATUS = {
  in_stock: { label: "In stock", Icon: CircleCheckIcon, className: "text-success" },
  low_stock: { label: "Low stock, only a few left", Icon: CircleAlertIcon, className: "text-warning" },
  sold_out: { label: "Sold out", Icon: CircleXIcon, className: "text-destructive" },
};

export function StockStatus({ status }: { status: components["schemas"]["StockStatus"] }) {
  const { label, Icon, className } = STATUS[status];
  return (
    <p className={cn("flex items-center gap-1.5 text-sm font-medium", className)}>
      <Icon aria-hidden className="size-4" />
      {label}
    </p>
  );
}
