import { PackageOpenIcon, SearchIcon, ShoppingCartIcon, Trash2Icon } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Breadcrumb } from "@/components/breadcrumb";
import { CartLinesSkeleton } from "@/components/cart-lines";
import { CategoryTile, CategoryTileSkeleton } from "@/components/category-tile";
import { EmptyState } from "@/components/empty-state";
import { Field } from "@/components/field";
import { HighlightedText } from "@/components/highlighted-text";
import { CountdownRing } from "@/components/hold-countdown";
import { Notice } from "@/components/notice";
import { OrderItems } from "@/components/order-items";
import { PhotoGallery } from "@/components/photo-gallery";
import { Price } from "@/components/price";
import { ProductCard, ProductCardSkeleton } from "@/components/product-card";
import { RatingHistogram } from "@/components/rating-histogram";
import { RatingStars } from "@/components/rating-stars";
import { ReviewCard, ReviewCardSkeleton } from "@/components/review-card";
import { ShopperAvatar } from "@/components/shopper-avatar";
import { ShopperListSkeleton } from "@/components/shopper-list";
import { StockStatus } from "@/components/stock-status";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

import {
  AccountPanelDemo,
  CardCartDemo,
  CartLinesDemo,
  CheckoutProgressDemo,
  DialogDemo,
  ErrorStateDemo,
  FilterChipDemo,
  LoadingButtonDemo,
  LoadMoreDemo,
  OptionSelectDemo,
  PopoverDemo,
  QuantityDemo,
  RetryingStateDemo,
  SearchComboboxDemo,
  SheetDemo,
  ShopperListDemo,
  SortSelect,
  ToastDemo,
} from "./demos";
import { PRODUCTS, REVIEWS } from "./products";

export const metadata: Metadata = {
  title: "Design system",
  robots: { index: false },
};

const SECTIONS = [
  "Color",
  "Type",
  "Layout",
  "Button",
  "Input",
  "Select",
  "Checkbox",
  "Badge",
  "Filter chip",
  "Search suggestions",
  "Highlighted text",
  "Price",
  "Rating stars",
  "Product card",
  "Category tile",
  "Breadcrumb",
  "Photo gallery",
  "Stock status",
  "Quantity",
  "Cart lines",
  "Checkout progress",
  "Hold countdown",
  "Order items",
  "Reviews",
  "Shoppers",
  "Load more",
  "Skeleton",
  "Notice",
  "Toast",
  "Popover",
  "Sheet",
  "Dialog",
  "Empty state",
  "Error state",
] as const;

const slug = (title: string) => title.toLowerCase().replaceAll(" ", "-");

function Section({
  title,
  note,
  children,
}: {
  title: (typeof SECTIONS)[number];
  note: string;
  children: ReactNode;
}) {
  return (
    <section
      id={slug(title)}
      aria-labelledby={`${slug(title)}-title`}
      className="grid scroll-mt-4 gap-6 border-t py-10 lg:grid-cols-4 lg:gap-8"
    >
      <div className="flex flex-col gap-2">
        <h2 id={`${slug(title)}-title`} className="text-2xl font-semibold">
          {title}
        </h2>
        <p className="max-w-prose text-sm text-pretty text-muted-foreground">{note}</p>
      </div>
      <div className="flex min-w-0 flex-col gap-8 lg:col-span-3">{children}</div>
    </section>
  );
}

/** A specimen with the name of its state. */
function State({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-2">
      <p className="text-xs text-muted-foreground">{name}</p>
      {children}
    </div>
  );
}

const SWATCHES = [
  {
    name: "Neutrals",
    colors: [
      ["background", "bg-background"],
      ["card", "bg-card"],
      ["muted", "bg-muted"],
      ["border", "bg-border"],
      ["input", "bg-input"],
      ["muted-foreground", "bg-muted-foreground"],
      ["foreground", "bg-foreground"],
      ["mat", "bg-mat"],
    ],
  },
  {
    name: "Accent and status",
    colors: [
      ["primary", "bg-primary"],
      ["primary-hover", "bg-primary-hover"],
      ["success", "bg-success"],
      ["success-soft", "bg-success-soft"],
      ["warning", "bg-warning"],
      ["warning-soft", "bg-warning-soft"],
      ["destructive", "bg-destructive"],
      ["destructive-soft", "bg-destructive-soft"],
    ],
  },
  {
    name: "Loud: only sale prices and stock bars",
    colors: [
      ["sale", "bg-sale"],
      ["stock", "bg-stock"],
    ],
  },
];

const VARIANTS = ["default", "secondary", "outline", "ghost", "destructive", "link"] as const;

const BUTTON_STATES = [
  { name: "" },
  { name: "hover", "data-show": "hover" },
  { name: "focus", "data-show": "focus" },
  { name: "loading", loading: true },
  { name: "disabled", disabled: true },
];

const ORDER_ITEMS = [
  {
    product_id: "oil",
    title: "Machine Oil, 32 oz Bottle",
    quantity: 1,
    unit_price: "108.16",
    line_total: "108.16",
  },
  {
    product_id: "toolbox",
    title: "Steel Toolbox with Removable Tray",
    quantity: 2,
    unit_price: "17.24",
    line_total: "34.48",
  },
];

const SPACING = [
  ["1", "w-1"],
  ["2", "w-2"],
  ["3", "w-3"],
  ["4", "w-4"],
  ["6", "w-6"],
  ["8", "w-8"],
  ["10", "w-10"],
  ["16", "w-16"],
];

const CHECKBOXES = [
  { id: "off", label: "Not checked" },
  { id: "on", label: "Checked", defaultChecked: true },
  { id: "some", label: "Some of a group", defaultChecked: "indeterminate" },
  { id: "hover", label: "Hover", "data-show": "hover" },
  { id: "focus", label: "Focus", "data-show": "focus" },
  { id: "disabled", label: "Disabled", disabled: true },
  { id: "disabled-on", label: "Disabled, checked", disabled: true, defaultChecked: true },
  { id: "invalid", label: "Invalid", "aria-invalid": true },
] as const;

export default function DesignPage() {
  return (
    <div className="mx-auto w-full max-w-page px-4 sm:px-6 lg:px-8">
      <header className="flex items-center justify-between gap-4 py-4">
        <Link href="/" className="rounded-sm font-display text-xl font-bold focus-ring">
          Cartwise
        </Link>
        <ThemeToggle />
      </header>

      <main>
        <div className="grid gap-8 pt-10 pb-12 lg:grid-cols-4">
          <h1 className="text-4xl leading-tight font-medium sm:text-5xl lg:col-span-3">
            Design system
          </h1>
          <p className="text-muted-foreground lg:row-start-2 lg:col-span-2">
            Every component of the store in every state. Products and their photos carry the color;
            the interface around them stays quiet.
          </p>
          <nav aria-label="Components" className="lg:col-span-4">
            <ul className="flex flex-wrap gap-x-5 gap-y-1">
              {SECTIONS.map((title) => (
                <li key={title}>
                  <a
                    href={`#${slug(title)}`}
                    className="inline-block rounded-sm py-1 text-sm underline decoration-input underline-offset-4 transition-colors focus-ring hover:decoration-foreground"
                  >
                    {title}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </div>

        <Section
          title="Color"
          note="Warm grays, one blueprint-blue accent, three status colors. Each token has a light and a dark value."
        >
          {SWATCHES.map(({ name, colors }) => (
            <div key={name} className="flex flex-col gap-3">
              <h3 className="text-sm font-medium">{name}</h3>
              <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {colors.map(([token, background]) => (
                  <li key={token} className="flex flex-col gap-1.5">
                    <div className={`h-14 rounded-md border ${background}`} />
                    <span className="text-xs text-muted-foreground">{token}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </Section>

        <Section
          title="Type"
          note="Hepta Slab for headings and prices, Geist for everything else. Digits in prices have equal widths."
        >
          <div className="flex flex-col gap-4">
            <p className="font-display text-4xl font-medium text-balance sm:text-5xl">Measure twice, buy once</p>
            <p className="font-display text-2xl font-semibold">Calipers, gauges and rulers</p>
            <p className="font-display text-xl font-semibold">Order summary</p>
          </div>
          <div className="flex max-w-prose flex-col gap-4">
            <p>
              Body, 16 px. Stainless steel jaws measure inside, outside, depth and step. The display
              switches between inches, fractions and millimeters.
            </p>
            <p className="text-sm">Interface, 14 px. Labels, buttons, product titles and hints.</p>
            <p className="text-xs text-muted-foreground">Small print, 12 px. Counts and captions.</p>
          </div>
        </Section>

        <Section
          title="Layout"
          note="Spacing in steps of 4 px, pages up to 1280 px wide, and a fixed shape for every image so nothing jumps."
        >
          <ul className="flex flex-wrap items-end gap-4">
            {SPACING.map(([step, width]) => (
              <li key={step} className="flex flex-col gap-1.5">
                <div className={`h-6 bg-primary ${width}`} />
                <span className="text-xs text-muted-foreground tabular-nums">
                  {Number(step) * 4} px
                </span>
              </li>
            ))}
          </ul>
          <div className="grid grid-cols-6 items-end gap-3 text-xs text-mat-foreground sm:gap-4">
            <div className="flex aspect-product items-end rounded-md bg-mat p-2">1:1</div>
            <div className="col-span-2 flex aspect-category items-end rounded-md bg-mat p-2">
              4:3 category
            </div>
            <div className="col-span-3 flex aspect-banner items-end rounded-md bg-mat p-2">
              21:9 banner
            </div>
          </div>
        </Section>

        <Section
          title="Button"
          note="One default button per view. A loading button keeps its label, its width and the keyboard focus."
        >
          {VARIANTS.map((variant) => (
            <div key={variant} className="grid grid-cols-2 gap-x-4 gap-y-5 md:grid-cols-5">
              {BUTTON_STATES.map(({ name, ...props }) => (
                <State key={name} name={name ? `${variant}, ${name}` : variant}>
                  <Button variant={variant} {...props}>
                    Add to cart
                  </Button>
                </State>
              ))}
            </div>
          ))}
          <div className="flex flex-wrap items-start gap-4">
            <State name="sm">
              <Button size="sm">Apply</Button>
            </State>
            <State name="default">
              <Button>Apply</Button>
            </State>
            <State name="lg">
              <Button size="lg">Check out</Button>
            </State>
            <State name="with icon">
              <Button>
                <ShoppingCartIcon aria-hidden />
                Add to cart
              </Button>
            </State>
            <State name="icon">
              <Button variant="outline" size="icon" aria-label="Remove item">
                <Trash2Icon aria-hidden />
              </Button>
            </State>
            <State name="as a link">
              <Button asChild variant="outline">
                <Link href="/">Go to the store</Link>
              </Button>
            </State>
            <State name="live">
              <LoadingButtonDemo />
            </State>
          </div>
        </Section>

        <Section
          title="Input"
          note="Always with a label. An error replaces the hint and says how to fix the problem."
        >
          <div className="grid gap-6 sm:grid-cols-2">
            <Field id="input-empty" label="Email" hint="We send your receipt here.">
              {(control) => <Input {...control} type="email" placeholder="name@example.com" />}
            </Field>
            <Field id="input-filled" label="Filled">
              {(control) => <Input {...control} defaultValue="Digital caliper" />}
            </Field>
            <Field id="input-hover" label="Hover">
              {(control) => <Input {...control} data-show="hover" />}
            </Field>
            <Field id="input-focus" label="Focus">
              {(control) => <Input {...control} data-show="focus" />}
            </Field>
            <Field id="input-error" label="ZIP code" error="Enter a ZIP code with 5 digits.">
              {(control) => <Input {...control} defaultValue="9410" inputMode="numeric" />}
            </Field>
            <Field id="input-disabled" label="Disabled" hint="Set by your account.">
              {(control) => <Input {...control} disabled defaultValue="United States" />}
            </Field>
          </div>
        </Section>

        <Section title="Select" note="Works with the arrow keys and by typing the first letters.">
          <div className="grid gap-6 sm:grid-cols-2">
            <Field id="select-empty" label="Sort by" hint="Open it to see groups and disabled items.">
              {(control) => <SortSelect {...control} />}
            </Field>
            <Field id="select-chosen" label="Chosen">
              {(control) => <SortSelect {...control} initial="rating" />}
            </Field>
            <Field id="select-error" label="Error" error="Choose how to sort the results.">
              {(control) => <SortSelect {...control} />}
            </Field>
            <Field id="select-disabled" label="Disabled">
              {(control) => <SortSelect {...control} disabled initial="popularity" />}
            </Field>
          </div>
          <State name="label in front, above a list">
            <OptionSelectDemo />
          </State>
        </Section>

        <Section title="Checkbox" note="The label is part of the target, so it is easy to hit.">
          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2 xl:grid-cols-4">
            {CHECKBOXES.map(({ id, label, ...props }) => (
              <div key={id} className="flex items-center gap-3">
                <Checkbox id={`checkbox-${id}`} {...props} />
                <Label htmlFor={`checkbox-${id}`} className="py-1.5 font-normal">
                  {label}
                </Label>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Badge" note="A short fact about a product or an order, never a button.">
          <div className="flex flex-wrap gap-3">
            <Badge>Pack of 100</Badge>
            <Badge variant="outline">Latex free</Badge>
            <Badge variant="success">Delivered</Badge>
            <Badge variant="warning">Only 3 left</Badge>
            <Badge variant="destructive">Sold out</Badge>
            <Badge variant="sale">25% off</Badge>
          </div>
        </Section>

        <Section title="Filter chip" note="An active filter. The whole chip is the button that removes it.">
          <FilterChipDemo />
        </Section>

        <Section
          title="Search suggestions"
          note="In the header and in the command palette, Ctrl+K or ⌘K. The focus stays in the input; the arrow keys move the highlight."
        >
          <SearchComboboxDemo />
        </Section>

        <Section
          title="Highlighted text"
          note="The words of a search in a title, also as singular or plural."
        >
          <p className="text-sm font-medium">
            <HighlightedText text="Titanium Drill Bit Set, 21 Pieces, for Cordless Drills" query="drill bits" />
          </p>
        </Section>

        <Section
          title="Price"
          note="Raised cents, as on a price ticket. A sale shows the new price in color and strikes the old one."
        >
          <div className="grid gap-6 sm:grid-cols-3">
            <State name="lg, product page">
              <Price size="lg" amount="123.79" />
            </State>
            <State name="md, product card">
              <Price amount="22.99" />
            </State>
            <State name="sm, table row">
              <Price size="sm" amount="10.59" />
            </State>
            <State name="lg, sale">
              <Price size="lg" amount="99.00" compareAt="123.79" />
            </State>
            <State name="md, sale">
              <Price amount="17.24" compareAt="22.99" />
            </State>
            <State name="sm, sale">
              <Price size="sm" amount="7.94" compareAt="10.59" />
            </State>
          </div>
          <State name="equal digit widths">
            <div className="flex flex-col items-end gap-1">
              <Price size="sm" amount="1111.11" />
              <Price size="sm" amount="988.88" />
              <Price size="sm" amount="40.04" />
            </div>
          </State>
        </Section>

        <Section
          title="Rating stars"
          note="The nearest half star, in ink so it does not compete with the price. Screen readers get the exact value."
        >
          <div className="grid grid-cols-2 gap-6 sm:grid-cols-4">
            {[
              ["full, 5", 5, 28],
              ["half, 4.5", 4.5, 201742],
              ["rounded, 3.2", 3.2, 1],
              ["low, 0.5", 0.5, 3],
            ].map(([name, value, count]) => (
              <State key={name} name={String(name)}>
                <RatingStars value={Number(value)} count={Number(count)} />
              </State>
            ))}
            <State name="md">
              <RatingStars size="md" value={4.7} count={53613} />
            </State>
            <State name="none">
              <RatingStars value={0} count={0} />
            </State>
          </div>
        </Section>

        <Section
          title="Product card"
          note="The photo first, then the price. The whole card is one link; the button on the photo adds one unit to the cart."
        >
          <ul className="grid grid-cols-2 gap-x-4 gap-y-10 md:grid-cols-3 md:gap-x-6">
            {PRODUCTS.map(({ state, ...card }) => (
              <li key={state} className="flex flex-col gap-3">
                <p className="text-xs text-muted-foreground">{state}</p>
                <ProductCard
                  href="#product-card"
                  {...card}
                  action={<CardCartDemo title={card.product.title} />}
                />
              </li>
            ))}
            <li className="flex flex-col gap-3">
              <p className="text-xs text-muted-foreground">loading</p>
              <ProductCardSkeleton />
            </li>
          </ul>
        </Section>

        <Section
          title="Category tile"
          note="The photo of a product stands for the category. The whole tile is one link."
        >
          <div className="grid grid-cols-2 gap-x-4 gap-y-8 md:grid-cols-3 md:gap-x-6">
            <CategoryTile
              name="Packing Supplies"
              productCount={1926}
              href="#category-tile"
              imageUrl="/design/tape.svg"
            />
            <CategoryTile name="Raw Materials" productCount={1} href="#category-tile" imageUrl={null} />
            <CategoryTileSkeleton />
          </div>
        </Section>

        <Section title="Breadcrumb" note="From the top category down. The current page is no link.">
          <Breadcrumb
            items={[
              { label: "Home", href: "/" },
              { label: "Industrial Hardware", href: "#breadcrumb" },
              { label: "Hinges" },
            ]}
          />
        </Section>

        <Section
          title="Photo gallery"
          note="Click a small photo, or move between them with the arrow keys."
        >
          <div className="grid gap-6 sm:grid-cols-2">
            <State name="several photos, the last one broken">
              <div className="w-full">
                <PhotoGallery
                  title="Steel Toolbox"
                  images={[
                    "/design/toolbox.svg",
                    "/design/level.svg",
                    "/design/bottle.svg",
                    "/design/missing.svg",
                  ]}
                />
              </div>
            </State>
            <State name="no photo">
              <div className="w-full">
                <PhotoGallery title="Steel Wool" images={[]} />
              </div>
            </State>
          </div>
        </Section>

        <Section title="Stock status" note="An icon and words, so it never depends on color alone.">
          <div className="flex flex-wrap gap-x-8 gap-y-3">
            <StockStatus status="in_stock" />
            <StockStatus status="low_stock" />
            <StockStatus status="sold_out" />
          </div>
        </Section>

        <Section title="Quantity" note="Buttons, typing and the arrow keys all work.">
          <div className="flex flex-wrap gap-8">
            <State name="live, up to 5">
              <QuantityDemo />
            </State>
            <State name="disabled">
              <QuantityDemo disabled />
            </State>
          </div>
        </Section>

        <Section
          title="Cart lines"
          note="In the drawer and on the cart page. A lowered quantity is explained at its line; sold-out items are apart and do not count."
        >
          <State name="live, one at the limit, one sold out">
            <CartLinesDemo />
          </State>
          <State name="loading">
            <div className="w-full max-w-xl">
              <CartLinesSkeleton />
            </div>
          </State>
        </Section>

        <Section title="Checkout progress" note="Finished steps lead back; later ones are only text.">
          <CheckoutProgressDemo />
        </Section>

        <Section
          title="Hold countdown"
          note="How long the stock is kept for the shopper. It turns to the warning color in the last minute."
        >
          <div className="flex flex-wrap gap-8">
            <State name="normal">
              <CountdownRing secondsLeft={462} totalSeconds={600} />
            </State>
            <State name="last minute">
              <CountdownRing secondsLeft={41} totalSeconds={600} />
            </State>
            <State name="ended">
              <CountdownRing secondsLeft={0} totalSeconds={600} />
            </State>
          </div>
        </Section>

        <Section title="Order items" note="What is on hold or ordered, at its final price.">
          <div className="max-w-sm">
            <OrderItems
              items={ORDER_ITEMS}
              total="142.64"
              images={{ oil: "/design/bottle.svg", toolbox: "/design/toolbox.svg" }}
            />
          </div>
        </Section>

        <Section
          title="Reviews"
          note="Bars in ink, like the stars. Long reviews start folded."
        >
          <div className="max-w-sm">
            <RatingHistogram stars={{ "5": 1240, "4": 310, "3": 96, "2": 1, "1": 0 }} />
          </div>
          <div className="grid gap-8 sm:grid-cols-2">
            {REVIEWS.map((review) => (
              <ReviewCard key={review.id} review={review} />
            ))}
            <ReviewCardSkeleton />
          </div>
        </Section>

        <Section
          title="Shoppers"
          note="Whom a visitor can sign in as, and the menu in the header after that. Each row is one button."
        >
          <State name="avatars, with initials">
            <div className="flex items-center gap-3">
              <ShopperAvatar name="Maya Torres" />
              <ShopperAvatar name="Owen Clarke" className="size-8 text-xs" />
            </div>
          </State>
          <div className="grid gap-8 sm:grid-cols-2">
            <State name="list, one signed in">
              <div className="w-full px-3">
                <ShopperListDemo />
              </div>
            </State>
            <State name="signing in">
              <div className="w-full px-3">
                <ShopperListDemo choosing />
              </div>
            </State>
            <State name="loading">
              <div className="w-full px-3">
                <ShopperListSkeleton />
              </div>
            </State>
            <State name="account menu">
              <div className="w-72 max-w-full rounded-lg border bg-popover p-6 text-popover-foreground shadow-lg">
                <AccountPanelDemo />
              </div>
            </State>
          </div>
        </Section>

        <Section title="Load more" note="Says how much of a long list is on the page.">
          <LoadMoreDemo />
        </Section>

        <Section
          title="Skeleton"
          note="Same size as what it stands for. There are no spinners in the store."
        >
          <div className="grid gap-6 sm:grid-cols-3">
            <State name="photo">
              <Skeleton variant="photo" />
            </State>
            <State name="text, three lines">
              <div className="flex w-full flex-col">
                <Skeleton variant="text" />
                <Skeleton variant="text" />
                <Skeleton variant="text" className="w-2/3" />
              </div>
            </State>
            <div className="flex flex-col gap-6">
              <State name="control">
                <Skeleton variant="control" />
              </State>
              <State name="block, any size">
                <Skeleton className="h-8 w-24" />
              </State>
            </div>
          </div>
        </Section>

        <Section
          title="Notice"
          note="Something to know before going on, next to what it is about. It stays until it is no longer true."
        >
          <div className="flex w-full max-w-xl flex-col gap-4">
            <Notice title="This store is a demo. Don't enter a real card.">
              <p>Pay with the test card.</p>
            </Notice>
            <Notice
              variant="warning"
              title="Sold out, so not part of this order"
              action={
                <Button variant="outline" size="sm">
                  Remove it from your cart
                </Button>
              }
            >
              <p>Spirit Level, 24 in</p>
            </Notice>
            <Notice variant="destructive" title="The payment didn't go through">
              <p>The card was declined. You are not charged.</p>
            </Notice>
          </div>
        </Section>

        <Section title="Toast" note="Confirms something that already happened, and offers a way back.">
          <ToastDemo />
        </Section>

        <Section title="Popover" note="Choices that belong to a button, like the category menu.">
          <PopoverDemo />
        </Section>

        <Section
          title="Sheet"
          note="A side task that keeps the page in reach: the cart, or filters on a phone."
        >
          <SheetDemo />
        </Section>

        <Section title="Dialog" note="Only for a decision that can't wait. Escape always closes it.">
          <DialogDemo />
        </Section>

        <Section title="Empty state" note="Says why there is nothing here and what to do next.">
          <EmptyState
            icon={SearchIcon}
            title="No results for “calipper”"
            description="Check the spelling, or search for the kind of tool instead of a model number."
            action={<Button variant="outline">Clear search</Button>}
          />
          <EmptyState
            icon={PackageOpenIcon}
            title="No orders yet"
            description="Orders appear here as soon as you check out."
          />
        </Section>

        <Section title="Error state" note="Says what failed. Retry shows its progress in place.">
          <ErrorStateDemo />
          <RetryingStateDemo />
        </Section>
      </main>
    </div>
  );
}
