import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

// The API sends every price in US dollars.
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** For a price inside a text, such as "Pay $19.99". Everywhere else, use Price. */
export const formatPrice = (amount: string) => dollars.format(Number(amount));

const priceVariants = cva(
  "inline-flex flex-wrap items-baseline gap-x-2 font-display leading-none font-semibold tabular-nums",
  {
    variants: { size: { sm: "text-sm", md: "text-xl", lg: "text-4xl" } },
    defaultVariants: { size: "md" },
  },
);

/** The amount with small raised cents, as on a price ticket. Its text stays "$19.99". */
function Ticket({ amount }: { amount: string }) {
  const parts = dollars.formatToParts(Number(amount));
  const point = parts.findIndex((part) => part.type === "decimal");
  const text = (from: number, to?: number) =>
    parts
      .slice(from, to)
      .map((part) => part.value)
      .join("");
  return (
    <>
      {text(0, point)}
      <span className="sr-only">{text(point, point + 1)}</span>
      <span className="ml-px align-super text-[0.55em]">{text(point + 1)}</span>
    </>
  );
}

type PriceProps = VariantProps<typeof priceVariants> & {
  /** In US dollars, as the API sends it: "19.99". */
  amount: string;
  /** The price before the sale. Ignored unless it is higher than `amount`. */
  compareAt?: string | null;
  className?: string;
};

export function Price({ amount, compareAt, size, className }: PriceProps) {
  const onSale = compareAt != null && Number(compareAt) > Number(amount);
  // Raised cents are too small to read at the smallest size.
  const current = size === "sm" ? dollars.format(Number(amount)) : <Ticket amount={amount} />;

  return (
    <span className={cn(priceVariants({ size }), className)}>
      <span className={onSale ? "text-sale" : undefined}>
        {onSale && <span className="sr-only">Sale price </span>}
        {current}
      </span>
      {onSale && (
        <s
          className={cn(
            "font-sans font-normal text-muted-foreground",
            size === "lg" ? "text-lg" : "text-sm",
          )}
        >
          <span className="sr-only">Regular price </span>
          {dollars.format(Number(compareAt))}
        </s>
      )}
    </span>
  );
}
