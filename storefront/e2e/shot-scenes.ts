// The states of the cart and the checkout, for screenshots. The answers of the API are made up here
// from products of the catalog, so taking screenshots holds no stock and places no orders.

import { expect, type Page } from "@playwright/test";

import type { components } from "../src/lib/api/commerce-api";
import { fillDetails, goToReview, payButton } from "./store";

type Schemas = components["schemas"];
type Scene = {
  /** Before the page opens. */
  prepare?: (page: Page) => Promise<void>;
  /** On the open page. */
  act?: (page: Page) => Promise<void>;
};

const API = process.env.COMMERCE_API_URL ?? "http://127.0.0.1:8101";
const HOLD_SECONDS = 600;

type StoreOptions = {
  quantities?: number[];
  /** Also a product that sold out. */
  soldOut?: boolean;
  secondsLeft?: number;
  /** Answers for POST /checkout/holds and POST /checkout; an error code, or "none" for no answer. */
  holds?: "none" | "out_of_stock";
  payment?: "none" | "payment_declined" | "slow";
  cart?: "none";
};

const error = (code: string, message: string, fields = {}) => ({
  error: { code, message, ...fields },
});

function store(options: StoreOptions = {}) {
  const { quantities = [2, 1], soldOut, secondsLeft = HOLD_SECONDS - 78 } = options;
  return async (page: Page) => {
    const response = await page.request.get(`${API}/products?limit=${quantities.length + 1}`);
    const { items: products } = (await response.json()) as Schemas["ProductPage"];
    const toItem = (index: number, quantity: number, sold = false): Schemas["CartItem"] => ({
      product_id: products[index].id,
      title: products[index].title,
      price: products[index].price,
      image_url: products[index].image_url,
      stock_status: sold ? "sold_out" : "in_stock",
      quantity,
      line_total: (Number(products[index].price) * quantity).toFixed(2),
    });
    const items = quantities.map((quantity, index) => toItem(index, quantity));
    const sum = () => items.reduce((total, item) => total + Number(item.line_total), 0).toFixed(2);
    const cart = (): Schemas["Cart"] => ({
      items,
      sold_out_items: soldOut ? [toItem(quantities.length, 1, true)] : [],
      subtotal: sum(),
    });
    const held = () => items.map(({ price, ...item }) => ({ ...item, unit_price: price }));
    const id = "0b8f6a52-6d1e-4c0b-9a34-5f1d7c2e8a90";

    await page.route("**/api/commerce/cart", (route) =>
      options.cart === "none" ? route.abort() : route.fulfill({ json: cart() }),
    );
    // The API lowers every change to 5.
    await page.route("**/api/commerce/cart/items/*", (route) => {
      if (route.request().method() === "DELETE") {
        items.splice(0, 1);
        return route.fulfill({ json: cart() });
      }
      items[0] = toItem(0, 5);
      const message = "You can have at most 5 of one product.";
      return route.fulfill({ json: { product_id: items[0].product_id, quantity: 5, message, cart: cart() } });
    });
    await page.route("**/checkout/holds", (route) => {
      if (options.holds === "none") return route.abort();
      if (options.holds === "out_of_stock") {
        const short_items = [
          { product_id: items[0].product_id, requested: items[0].quantity, available: 1 },
          { product_id: items[1].product_id, requested: items[1].quantity, available: 0 },
        ];
        const json = error("out_of_stock", "There is not enough stock", { short_items });
        return route.fulfill({ status: 409, json });
      }
      const checkout: Schemas["CheckoutHolds"] = {
        checkout_id: id,
        expires_at: new Date(Date.now() + secondsLeft * 1000).toISOString(),
        items: held(),
        sold_out_items: cart().sold_out_items,
        total: sum(),
      };
      return route.fulfill({ status: 201, json: checkout });
    });
    let order: Schemas["PlacedOrder"] | undefined;
    let shipping_address: Schemas["ShippingAddress"] | undefined;
    await page.route("**/api/commerce/orders/*", (route) =>
      route.fulfill({ json: { ...order, shipping_address } }),
    );
    await page.route("**/checkout/*/cancel", (route) => route.fulfill({ status: 204 }));
    await page.route("**/api/commerce/checkout", async (route) => {
      if (options.payment === "none") return route.abort();
      if (options.payment === "slow") return; // Never answers.
      if (options.payment === "payment_declined") {
        const message =
          "The card was declined. You are not charged. The items stay on hold until the checkout expires, so you can try another card";
        return route.fulfill({ status: 402, json: error("payment_declined", message) });
      }
      ({ shipping_address } = route.request().postDataJSON() as Schemas["CheckoutRequest"]);
      order = {
        order_id: "7c9e6679-7425-40de-944b-e07fc1f90ae7",
        checkout_id: id,
        status: "placed",
        items: held(),
        total: sum(),
        created_at: "2026-12-30T15:04:05Z",
      };
      items.length = 0;
      return route.fulfill({ status: 201, json: order });
    });
  };
}

const visible = (page: Page, text: string) => expect(page.getByText(text).first()).toBeVisible();

async function openDrawer(page: Page) {
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  await page.getByRole("banner").getByRole("link", { name: /^Cart(,|$)/ }).click();
  await expect(page.getByRole("dialog", { name: "Your cart" })).toBeVisible();
}

async function goToPayment(page: Page) {
  await fillDetails(page);
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await visible(page, "How do you want to pay?");
}

async function pay(page: Page) {
  await goToReview(page);
  await payButton(page).click();
}

export const SCENES: Record<string, Record<string, Scene>> = {
  "/cart": {
    page: { prepare: store() },
    "sold-out": {
      prepare: store({ soldOut: true }),
      act: async (page) => {
        await page.getByRole("button", { name: /^One more/ }).first().click();
        await visible(page, "You can have at most 5");
      },
    },
    empty: { prepare: store({ quantities: [] }) },
    error: { prepare: store({ cart: "none" }), act: (page) => visible(page, "Your cart didn't load") },
    drawer: { prepare: store({ soldOut: true }), act: openDrawer },
    "drawer-undo": {
      prepare: store(),
      act: async (page) => {
        await openDrawer(page);
        await page.getByRole("button", { name: /^Remove/ }).first().click();
        await visible(page, "Removed from your cart");
      },
    },
    "drawer-empty": { prepare: store({ quantities: [] }), act: openDrawer },
  },
  "/checkout": {
    details: { prepare: store() },
    "details-errors": {
      prepare: store(),
      act: async (page) => {
        await page.getByLabel("Email").fill("maya@example");
        await page.getByLabel("ZIP code").fill("627");
        await page.getByRole("button", { name: "Continue to payment" }).click();
        await visible(page, "Enter a full email address");
      },
    },
    payment: { prepare: store(), act: goToPayment },
    declined: {
      prepare: store({ payment: "payment_declined" }),
      act: async (page) => {
        await pay(page);
        await visible(page, "The payment didn't go through");
      },
    },
    review: { prepare: store(), act: goToReview },
    paying: {
      prepare: store({ payment: "slow" }),
      act: async (page) => {
        await pay(page);
        await visible(page, "Placing your order");
      },
    },
    "no-answer": {
      prepare: store({ payment: "none" }),
      act: async (page) => {
        await pay(page);
        await visible(page, "We don't know yet");
      },
    },
    "last-minute": { prepare: store({ secondsLeft: 48 }), act: goToPayment },
    "hold-ended": {
      prepare: store({ secondsLeft: 3 }),
      act: (page) => visible(page, "Reserve again"),
    },
    "sold-out": { prepare: store({ soldOut: true }), act: (page) => visible(page, "not part of this") },
    "out-of-stock": {
      prepare: store({ holds: "out_of_stock" }),
      act: (page) => visible(page, "There isn't enough left"),
    },
    error: {
      prepare: store({ holds: "none" }),
      act: (page) => visible(page, "Your items aren't on hold yet"),
    },
    confirmation: {
      prepare: store(),
      act: async (page) => {
        await pay(page);
        await visible(page, "Thank you, your order is placed");
        await page.waitForLoadState("networkidle");
      },
    },
  },
};
