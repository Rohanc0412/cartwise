"use client";

// The parts of /design that need a click handler or state.

import { type ComponentProps, useState } from "react";

import { AccountPanel } from "@/components/account-menu";
import { CardCartButton } from "@/components/add-to-cart-button";
import { CartLine, CartLines } from "@/components/cart-lines";
import { CheckoutProgress, type Step } from "@/components/checkout-progress";
import { ErrorState } from "@/components/error-state";
import { FilterChip } from "@/components/filter-chip";
import { LoadMore } from "@/components/load-more";
import { OptionSelect } from "@/components/option-select";
import { Price } from "@/components/price";
import { QuantityStepper } from "@/components/quantity-stepper";
import { QueryProvider } from "@/components/query-provider";
import { SearchCombobox } from "@/components/search-combobox";
import { ShopperList } from "@/components/shopper-list";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Sheet,
  SheetBody,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { toast } from "@/components/ui/toast";
import { applyEdits, type Cart, productOf } from "@/lib/cart";
import type { Shopper } from "@/lib/session-queries";

const SORTS = {
  popularity: "Most popular",
  rating: "Highest rated",
  price_asc: "Low to high",
  price_desc: "High to low",
};

/** Passes the label of the value to SelectValue: Radix alone shows it only after React starts. */
export function SortSelect({
  initial,
  disabled,
  ...control
}: { initial?: keyof typeof SORTS; disabled?: boolean } & ComponentProps<typeof SelectTrigger>) {
  const [sort, setSort] = useState<keyof typeof SORTS | "">(initial ?? "");
  return (
    <Select value={sort} onValueChange={(value) => setSort(value as keyof typeof SORTS)} disabled={disabled}>
      <SelectTrigger {...control}>
        <SelectValue placeholder="Choose an order">{sort && SORTS[sort]}</SelectValue>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="popularity">{SORTS.popularity}</SelectItem>
        <SelectItem value="rating">{SORTS.rating}</SelectItem>
        <SelectGroup>
          <SelectLabel>Price</SelectLabel>
          <SelectItem value="price_asc">{SORTS.price_asc}</SelectItem>
          <SelectItem value="price_desc">{SORTS.price_desc}</SelectItem>
        </SelectGroup>
        <SelectItem value="newest" disabled>
          Newest (not available)
        </SelectItem>
      </SelectContent>
    </Select>
  );
}

const CHIPS = ["Under $25", "4 stars and up", "Elite Medical Instruments EMI"];

export function FilterChipDemo() {
  const [chips, setChips] = useState(CHIPS);
  return (
    <div className="flex flex-wrap items-center gap-2">
      {chips.map((label) => (
        <FilterChip
          key={label}
          label={label}
          onRemove={() => setChips(chips.filter((other) => other !== label))}
        />
      ))}
      {chips.length < CHIPS.length && (
        <Button variant="link" size="sm" onClick={() => setChips(CHIPS)}>
          Bring them back
        </Button>
      )}
    </div>
  );
}

/** Closed until it has the focus, so /design needs no running API. */
export function SearchComboboxDemo() {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  return (
    <QueryProvider>
      <SearchCombobox text={text} onTextChange={setText} open={open} onNavigate={() => setOpen(false)}>
        {(input, list) => (
          <div className="flex max-w-lg flex-col gap-2">
            <Input {...input} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} />
            {list && (
              <div className="flex max-h-96 flex-col rounded-lg border bg-popover text-popover-foreground shadow-lg">
                {list}
              </div>
            )}
          </div>
        )}
      </SearchCombobox>
    </QueryProvider>
  );
}

export function LoadingButtonDemo() {
  const [loading, setLoading] = useState(false);
  return (
    <Button
      loading={loading}
      onClick={() => {
        setLoading(true);
        setTimeout(() => setLoading(false), 2000);
      }}
    >
      Press to load
    </Button>
  );
}

export function ToastDemo() {
  return (
    <div className="flex flex-wrap gap-3">
      <Button variant="outline" onClick={() => toast("Your list was saved")}>
        Neutral
      </Button>
      <Button
        variant="outline"
        onClick={() =>
          toast.success("Added to cart", {
            description: "Digital Caliper, 0–6 in",
            action: { label: "Undo", onClick: () => toast("Removed from cart") },
          })
        }
      >
        Success with action
      </Button>
      <Button
        variant="outline"
        onClick={() => toast.info("Prices include sales tax for your state")}
      >
        Info
      </Button>
      <Button
        variant="outline"
        onClick={() => toast.warning("Only 3 left, so we lowered the quantity to 3")}
      >
        Warning
      </Button>
      <Button
        variant="outline"
        onClick={() =>
          toast.error("The cart didn't update", { description: "Check your connection and try again." })
        }
      >
        Error
      </Button>
    </div>
  );
}

const SHEETS = [
  { side: "right", label: "Right" },
  { side: "left", label: "Left" },
  { side: "bottom", label: "Bottom" },
] as const;

export function SheetDemo() {
  return (
    <div className="flex flex-wrap gap-3">
      {SHEETS.map(({ side, label }) => (
        <Sheet key={side}>
          <SheetTrigger asChild>
            <Button variant="outline">{label}</Button>
          </SheetTrigger>
          <SheetContent side={side}>
            <SheetHeader>
              <SheetTitle>Your cart</SheetTitle>
              <SheetDescription>1 item, held for 15 minutes</SheetDescription>
            </SheetHeader>
            <SheetBody>
              <div className="flex items-baseline justify-between gap-4 border-y py-4">
                <p className="text-sm">Digital Caliper, 0–6 in</p>
                <Price amount="10.59" size="sm" />
              </div>
            </SheetBody>
            <SheetFooter>
              <Button size="lg">Check out</Button>
            </SheetFooter>
          </SheetContent>
        </Sheet>
      ))}
    </div>
  );
}

export function DialogDemo() {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="outline" className="self-start">Open dialog</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Empty your cart?</DialogTitle>
          <DialogDescription>
            This removes all 4 items. You can&apos;t undo it.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Keep items</Button>
          </DialogClose>
          <DialogClose asChild>
            <Button variant="destructive">Empty cart</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ErrorStateDemo() {
  const [retrying, setRetrying] = useState(false);
  return (
    <ErrorState
      title="Products didn't load"
      retrying={retrying}
      onRetry={() => {
        setRetrying(true);
        setTimeout(() => setRetrying(false), 2000);
      }}
    />
  );
}

export function RetryingStateDemo() {
  return <ErrorState title="Products didn't load" retrying onRetry={() => {}} />;
}

export function OptionSelectDemo() {
  const [sort, setSort] = useState<keyof typeof SORTS>("rating");
  return <OptionSelect label="Order" value={sort} options={SORTS} onValueChange={setSort} />;
}

export function QuantityDemo({ disabled }: { disabled?: boolean }) {
  const [quantity, setQuantity] = useState(1);
  return (
    <QuantityStepper value={quantity} onValueChange={setQuantity} max={5} disabled={disabled} />
  );
}

export function CardCartDemo({ title }: { title: string }) {
  return <CardCartButton title={title} onClick={() => toast.success("Added to cart", { description: title })} />;
}

const line = { stock_status: "in_stock", quantity: 1 } as const;
const CART: Cart = {
  items: [
    {
      ...line,
      product_id: "oil",
      title: "Machine Oil, 32 oz Bottle",
      price: "108.16",
      image_url: "/design/bottle.svg",
      line_total: "108.16",
    },
    {
      ...line,
      product_id: "toolbox",
      title: "Steel Toolbox with Removable Tray and Two Locking Latches, Rust Resistant, for Workshop",
      price: "17.24",
      image_url: "/design/toolbox.svg",
      quantity: 5,
      line_total: "86.20",
    },
  ],
  sold_out_items: [
    {
      ...line,
      product_id: "level",
      title: "Spirit Level, 24 in, with Shockproof End Caps",
      price: "10.59",
      image_url: "/design/level.svg",
      line_total: "10.59",
      stock_status: "sold_out",
    },
  ],
  subtotal: "194.36",
};

export function CartLinesDemo() {
  const [cart, setCart] = useState(CART);
  return (
    <div className="w-full max-w-xl">
      <CartLines cart={cart}>
        {(item) => (
          <CartLine
            key={item.product_id}
            item={item}
            message={item.quantity >= 5 ? "You can have at most 5 of one product." : undefined}
            onQuantity={(quantity) =>
              setCart(applyEdits(cart, [{ kind: "update", product: productOf(item), quantity }]))
            }
            onRemove={() => setCart(CART)}
          />
        )}
      </CartLines>
    </div>
  );
}

export function CheckoutProgressDemo() {
  const [step, setStep] = useState<Step>("review");
  return <CheckoutProgress current={step} onStep={setStep} />;
}

export function PopoverDemo() {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" className="self-start">
          Open popover
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label="Example" className="w-72">
        <p className="text-sm">It closes with Escape or a click outside.</p>
      </PopoverContent>
    </Popover>
  );
}

export function LoadMoreDemo() {
  const [shown, setShown] = useState(24);
  const [loading, setLoading] = useState(false);
  const query = {
    hasNextPage: shown < 72,
    isFetchingNextPage: loading,
    isFetchNextPageError: false,
    fetchNextPage: () => {
      setLoading(true);
      setTimeout(() => {
        setLoading(false);
        setShown(shown + 24);
      }, 1000);
    },
  };
  return <LoadMore query={query} shown={shown} total={72} noun="products" />;
}

const SHOPPERS: Shopper[] = [
  {
    id: "maya",
    display_name: "Maya Torres",
    top_categories: ["Fasteners", "Adhesives, Sealants & Lubricants", "Cutting Tools"],
  },
  { id: "owen", display_name: "Owen Clarke", top_categories: ["Lab & Scientific Products"] },
  { id: "hana", display_name: "Hana Sato", top_categories: [] },
];

export function ShopperListDemo({ choosing }: { choosing?: boolean }) {
  const [current, setCurrent] = useState("maya");
  return (
    <ShopperList
      shoppers={SHOPPERS}
      currentId={current}
      choosingId={choosing ? "owen" : undefined}
      onChoose={({ id }) => setCurrent(id)}
    />
  );
}

export function AccountPanelDemo() {
  return <AccountPanel shopper={SHOPPERS[0]} onSwitch={() => {}} onSignOut={() => {}} />;
}
