import { expect, test } from "vitest";

import { applyEdits, type Cart, type CartItem, countUnits, productOf } from "@/lib/cart";

function item(id: string, price: string, quantity: number, soldOut = false): CartItem {
  return {
    product_id: id,
    title: id,
    price,
    image_url: null,
    stock_status: soldOut ? "sold_out" : "in_stock",
    quantity,
    line_total: (Number(price) * quantity).toFixed(2),
  };
}

const gloves = item("Gloves", "19.99", 1);
const tape = item("Tape", "0.10", 3);
const mask = item("Mask", "5.00", 1, true);
const cart: Cart = { items: [gloves, tape], sold_out_items: [mask], subtotal: "20.29" };

test("without edits it is the same cart", () => {
  expect(applyEdits(cart, [])).toBe(cart);
});

test("an update changes the line and the subtotal, exact to the cent", () => {
  const next = applyEdits(cart, [{ kind: "update", product: productOf(gloves), quantity: 3 }]);
  expect(next.items[0]).toMatchObject({ quantity: 3, line_total: "59.97" });
  expect(next.subtotal).toBe("60.27");
  expect(countUnits(next.items)).toBe(6);
});

test("a new product goes to its place in the order of the titles", () => {
  const product = { id: "Lamp", title: "Lamp", price: "2.50", image_url: null };
  const next = applyEdits(cart, [{ kind: "add", product, quantity: 2, total: 2 }]);
  expect(next.items.map(({ title }) => title)).toEqual(["Gloves", "Lamp", "Tape"]);
  expect(next.subtotal).toBe("25.29");
});

test("applying an add to a cart that has it already changes nothing", () => {
  const edit = { kind: "add", product: productOf(tape), quantity: 2, total: 5 } as const;
  const once = applyEdits(cart, [edit]);
  expect(once.items[1].quantity).toBe(5);
  expect(applyEdits(once, [edit])).toEqual(once);
});

test("edits run in order, and a removed product also leaves the sold-out items", () => {
  const next = applyEdits(cart, [
    { kind: "update", product: productOf(gloves), quantity: 4 },
    { kind: "remove", product: { id: "Gloves" } },
    { kind: "remove", product: { id: "Mask" } },
  ]);
  expect(next).toEqual({ items: [tape], sold_out_items: [], subtotal: "0.30" });
});

test("a sold-out product stays sold out until the server says something else", () => {
  const edit = { kind: "add", product: productOf(mask), quantity: 1, total: 1 } as const;
  expect(applyEdits(cart, [edit])).toEqual(cart);
});
