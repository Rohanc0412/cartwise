import { Price } from "@/components/price";
import { ProductPhoto } from "@/components/product-photo";
import type { components } from "@/lib/api/commerce-api";

type OrderItemsProps = {
  items: components["schemas"]["HeldItem"][];
  total: string;
  /** Photos by product. */
  images: Record<string, string | null>;
};

/** What is on hold or ordered, at its final price. Nothing here can change. */
export function OrderItems({ items, total, images }: OrderItemsProps) {
  return (
    <div className="flex flex-col gap-4">
      <ul className="flex flex-col gap-4">
        {items.map(({ product_id, title, quantity, line_total }) => (
          <li key={product_id} className="flex items-start gap-3">
            <div className="relative size-12 shrink-0 overflow-hidden rounded-md border bg-mat">
              <ProductPhoto src={images[product_id] ?? null} alt="" sizes="3rem" thumbnail />
            </div>
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <p className="line-clamp-2 text-sm leading-5">{title}</p>
              <p className="text-sm text-muted-foreground">Quantity {quantity}</p>
            </div>
            <Price amount={line_total} size="sm" className="shrink-0 pt-0.5" />
          </li>
        ))}
      </ul>
      <div className="flex items-baseline justify-between gap-4 border-t border-input pt-4">
        <span className="text-sm font-medium">Total</span>
        <Price amount={total} />
      </div>
    </div>
  );
}
