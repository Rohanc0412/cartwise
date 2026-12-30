// What the cart looks like while changes are on their way to the server. No requests here.

import type { components } from "@/lib/api/commerce-api";

export type Cart = components["schemas"]["Cart"];
export type CartItem = components["schemas"]["CartItem"];

/** What the cart shows of a product. */
export type CartProduct = { id: string } & Pick<CartItem, "title" | "price" | "image_url">;

export type CartEdit =
  /** `total` is the quantity after adding, so applying the edit twice changes nothing. */
  | { kind: "add"; product: CartProduct; quantity: number; total: number }
  | { kind: "update"; product: CartProduct; quantity: number }
  | { kind: "remove"; product: Pick<CartProduct, "id"> };

const toCents = (dollars: string) => Math.round(Number(dollars) * 100);
const toDollars = (cents: number) => (cents / 100).toFixed(2);

export const productOf = (item: CartItem): CartProduct => ({
  id: item.product_id,
  title: item.title,
  price: item.price,
  image_url: item.image_url,
});

/** Units that can be bought; sold-out items do not count. */
export const countUnits = (items: { quantity: number }[]) =>
  items.reduce((sum, { quantity }) => sum + quantity, 0);

export const formatUnits = (units: number) => `${units} ${units === 1 ? "item" : "items"}`;

/** The cart as it will be when the server accepts all edits. */
export function applyEdits(cart: Cart, edits: CartEdit[]): Cart {
  if (edits.length === 0) return cart;
  let items = cart.items;
  let soldOut = cart.sold_out_items;
  for (const edit of edits) {
    const { id } = edit.product;
    if (edit.kind === "remove") {
      items = items.filter((item) => item.product_id !== id);
      soldOut = soldOut.filter((item) => item.product_id !== id);
      continue;
    }
    const quantity = edit.kind === "add" ? edit.total : edit.quantity;
    const line_total = toDollars(toCents(edit.product.price) * quantity);
    if (items.some((item) => item.product_id === id)) {
      items = items.map((item) =>
        item.product_id === id ? { ...item, quantity, line_total } : item,
      );
    } else if (edit.kind === "add" && !soldOut.some((item) => item.product_id === id)) {
      const { title, price, image_url } = edit.product;
      const added = { product_id: id, title, price, image_url, quantity, line_total };
      // The server sorts by title too, so the item does not move when the answer comes.
      items = [...items, { ...added, stock_status: "in_stock" as const }].sort((a, b) =>
        a.title.localeCompare(b.title),
      );
    }
  }
  const cents = items.reduce((sum, item) => sum + toCents(item.line_total), 0);
  return { items, sold_out_items: soldOut, subtotal: toDollars(cents) };
}
