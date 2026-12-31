import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, type Request, test } from "@playwright/test";

import {
  fillCart,
  fillDetails,
  goToReview,
  otherShopper,
  payButton,
  pickProducts,
  pickScarceProduct,
  type Product,
  shortenHold,
  tabTo,
} from "./store";

// Needs commerce-api with Redis, a catalog and PAYMENT_PROVIDER=simulated. Every purchase here is a
// real order in the local database.

let first: Product;
let second: Product;

const isRemotePhoto = (url: URL) =>
  url.pathname === "/_next/image" && /^https?:/.test(url.searchParams.get("url") ?? "");

test.beforeEach(async ({ context, request }) => {
  // No photo host is reached, as in browse.spec.ts; also not from the other tabs of a test.
  await context.route(
    (url) => !["localhost", "127.0.0.1"].includes(url.hostname) || isRemotePhoto(url),
    (route) => route.abort(),
  );
  [first, second] = await pickProducts(request, 2);
});

const cartButton = (page: Page) =>
  page.getByRole("banner").getByRole("link", { name: /^Cart(,|$)/ });
const drawer = (page: Page) => page.getByRole("dialog", { name: "Your cart" });
const heading = (page: Page, name: string) => page.getByRole("heading", { name });
const alert = (page: Page) => page.getByRole("main").getByRole("alert");
const dollars = (amount: number) =>
  amount.toLocaleString("en-US", { style: "currency", currency: "USD" });

const isPost = (request: Request, path: string) =>
  request.method() === "POST" && new URL(request.url()).pathname === `/api/commerce${path}`;

/** The idempotency keys of all payments that the page sends from now on. */
function watchPayments(page: Page) {
  const keys: string[] = [];
  page.on("request", (request) => {
    if (isPost(request, "/checkout")) keys.push(request.headers()["idempotency-key"]);
  });
  return keys;
}

async function openCheckout(page: Page, items: [Product, number][]) {
  await page.goto("/cart");
  await fillCart(page, items);
  await page.goto("/checkout");
  await expect(heading(page, "Where should it go?")).toBeVisible();
}

async function expectOrder(page: Page) {
  await expect(page).toHaveURL(/\/order\/[0-9a-f-]{36}$/);
  await expect(heading(page, "Thank you, your order is placed")).toBeVisible();
}

test("a shopper buys two units, from the product page to the confirmation", async ({ page }) => {
  await page.goto(`/p/${first.id}`);
  await page.getByRole("button", { name: "One more" }).click();
  await page.getByRole("button", { name: "Add to cart", exact: true }).click();

  await expect(drawer(page).getByRole("link", { name: first.title })).toBeVisible();
  await expect(drawer(page).getByRole("spinbutton")).toHaveValue("2");
  const total = dollars(Number(first.price) * 2);
  await expect(drawer(page).getByText(total).first()).toBeVisible();
  await drawer(page).getByRole("link", { name: "Checkout" }).click();

  // Every mistake is explained, and the focus goes to the first one.
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await expect(page.getByLabel("Full name")).toBeFocused();
  await fillDetails(page);
  await page.getByLabel("ZIP code").fill("627");
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await expect(page.getByLabel("ZIP code")).toBeFocused();
  await expect(page.getByLabel("ZIP code")).toHaveAccessibleDescription(/5 digits/);
  await page.getByLabel("ZIP code").fill("62701");
  await page.getByRole("button", { name: "Continue to payment" }).click();

  // A number that is not a known test card could be a real one.
  await page.getByLabel("Card number").pressSequentially("4111111111111111");
  await expect(page.getByLabel("Card number")).toHaveValue("4111 1111 1111 1111");
  await page.getByRole("button", { name: "Continue to review" }).click();
  await expect(page.getByLabel("Card number")).toHaveAccessibleDescription(/Only test cards/);
  await page.getByRole("button", { name: "Fill in the test card" }).click();
  await page.getByRole("button", { name: "Continue to review" }).click();

  await expect(page.getByText("Visa ending in 4242")).toBeVisible();
  await expect(page.getByText("Springfield, IL 62701")).toBeVisible();
  await expect(payButton(page)).toHaveText(`Pay ${total}`);
  await payButton(page).click();

  await expectOrder(page);
  const id = page.url().split("/").pop()!;
  await expect(page.getByRole("main")).toContainText(id);
  await expect(page.getByRole("main")).toContainText(first.title);
  await expect(page.getByRole("main")).toContainText(total);
  await expect(heading(page, "What happens next")).toBeVisible();
  await expect(cartButton(page)).toHaveAccessibleName("Cart, 0 items");

  await page.reload();
  await expect(page.getByRole("main")).toContainText(id);
  await page.goBack();
  await expect(page.getByRole("link", { name: "See your last order" })).toBeVisible();
});

test("the order opens again after a reload and in a new tab, but only for its shopper", async ({
  page,
  context,
  browser,
  baseURL,
}) => {
  // A stand-in for every photo, because one that fails to load gives way to the placeholder.
  await context.route(isRemotePhoto, (route) =>
    route.fulfill({
      contentType: "image/svg+xml",
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>',
    }),
  );
  await openCheckout(page, [[first, 2]]);
  await goToReview(page);
  await payButton(page).click();
  await expectOrder(page);
  const url = page.url();
  const id = url.split("/").pop()!;
  const escaped = encodeURIComponent(first.images[0]).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const expectDetails = async (tab: Page) => {
    await expectOrder(tab);
    const main = tab.getByRole("main");
    await expect(main).toContainText(id);
    await expect(main).toContainText(first.title);
    await expect(main).toContainText("Quantity 2");
    await expect(main).toContainText(dollars(Number(first.price) * 2));
    await expect(main).toContainText("Maya Torres, 1 Main Street, Springfield, IL 62701");
    await expect(main).toContainText("no email is sent");
    const photo = main.getByRole("listitem").filter({ hasText: first.title }).locator("img");
    await expect(photo).toHaveAttribute("src", new RegExp(`url=${escaped}&`));
  };

  // Without the answer to the payment, only the API knows the order.
  await page.evaluate(() => sessionStorage.clear());
  await page.reload();
  await expectDetails(page);

  // An order from before the photos were stored.
  await page.route("**/api/commerce/orders/*", async (route) => {
    const response = await route.fetch();
    const order = await response.json();
    for (const item of order.items) item.image_url = null;
    await route.fulfill({ response, json: order });
  });
  await page.reload();
  await expectOrder(page);
  const row = page.getByRole("main").getByRole("listitem").filter({ hasText: first.title });
  await expect(row.locator("svg")).toBeVisible();
  await expect(row.locator("img")).toHaveCount(0);

  const tab = await context.newPage();
  await tab.goto(url);
  await expectDetails(tab);
  await tab.getByRole("button", { name: "Sign in", exact: true }).click();
  await tab.getByRole("dialog").getByRole("listitem").getByRole("button").first().click();
  const account = tab.getByRole("button", { name: /^Account of / });
  await expect(account).toBeVisible();
  await tab.reload();
  await expectDetails(tab);

  const stranger = await browser.newContext({ baseURL });
  const theirs = await stranger.newPage();
  await theirs.goto(url);
  await expect(theirs.getByText("We can't show this order here")).toBeVisible();
  await expect(theirs.getByRole("main")).not.toContainText(first.title);
  await stranger.close();

  await account.click();
  await tab.getByRole("button", { name: "Sign out" }).click();
  await expect(tab.getByText("We can't show this order here")).toBeVisible();
  await expect(tab.getByRole("main")).not.toContainText(first.title);
});

test("an order that doesn't load can be tried again, and a failed payment is named", async ({
  page,
}) => {
  await openCheckout(page, [[first, 1]]);
  await goToReview(page);
  await page.route("**/api/commerce/orders/*", (route) => route.abort());
  await payButton(page).click();
  // The answer to the payment is enough for the first visit.
  await expectOrder(page);
  await expect(page.getByRole("main")).toContainText(first.title);

  await page.evaluate(() => sessionStorage.clear());
  await page.reload();
  await expect(alert(page)).toContainText("Your order didn't load");
  await page.unroute("**/api/commerce/orders/*");
  await page.route("**/api/commerce/orders/*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), status: "payment_failed" } });
  });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(heading(page, "The payment for your order didn't go through")).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText("Thank you");
  await expect(page.getByRole("main")).toContainText("You are not charged");
});

test("a card adds its product, and the count changes before the server answers", async ({
  page,
}) => {
  await page.goto("/");
  const card = page.getByRole("main").getByRole("article").first();
  await expect(cartButton(page)).toHaveAccessibleName("Cart, 0 items");
  let answer = () => {};
  const waiting = new Promise<void>((resolve) => (answer = resolve));
  await page.route("**/cart/items", async (route) => {
    await waiting;
    await route.continue();
  });

  await card.getByRole("button", { name: /^Add to cart/ }).click();
  // The page behind the drawer is hidden for screen readers.
  await expect(page.locator("header a[href='/cart']")).toHaveAttribute("aria-label", "Cart, 1 item");
  await expect(drawer(page).getByRole("spinbutton")).toHaveValue("1");

  answer();
  await page.keyboard.press("Escape");
  await expect(card.getByRole("button", { name: /^Add to cart/ })).toBeFocused();
  await page.reload();
  await expect(cartButton(page)).toHaveAccessibleName("Cart, 1 item");
});

test("two tabs that a new visitor opens at once share one session and one cart", async ({
  page,
  context,
}) => {
  let sessions = 0;
  context.on("response", async (response) => {
    const cookie = await response.headerValue("set-cookie").catch(() => null);
    if (cookie?.startsWith("cartwise_session=")) sessions++;
  });
  // Without a turn for each tab, both ask before one of them has the cookie.
  const asked = new Set<Page>();
  let release = () => {};
  const bothAsked = new Promise<void>((resolve) => (release = resolve));
  await context.route("**/auth/me", async (route) => {
    if (asked.add(route.request().frame().page()).size === 2) release();
    await Promise.race([bothAsked, new Promise((resolve) => setTimeout(resolve, 1_500))]);
    await route.continue().catch(() => {}); // React in development cancels its first request.
  });

  const tabs: [Page, Product][] = [
    [page, first],
    [await context.newPage(), second],
  ];
  await Promise.all(
    tabs.map(async ([tab, { id }]) => {
      await tab.goto(`/p/${id}`);
      const added = tab.waitForResponse(/\/cart\/items$/);
      await tab.getByRole("button", { name: "Add to cart", exact: true }).click();
      expect((await added).status()).toBe(200);
    }),
  );
  await page.goto("/cart");
  const items = page.getByRole("main");
  await expect(items.getByRole("spinbutton")).toHaveCount(2);
  await expect(items.getByRole("link", { name: first.title })).toBeVisible();
  await expect(items.getByRole("link", { name: second.title })).toBeVisible();
  expect(sessions).toBe(1);
});

test("the cart shows changes at once and takes back those that fail", async ({ page }) => {
  await page.goto("/cart");
  await expect(page.getByText("Your cart is empty")).toBeVisible();
  await fillCart(page, [[first, 1]]);
  await page.reload();
  const quantity = page.getByRole("spinbutton", { name: `Quantity of ${first.title}` });
  await expect(quantity).toHaveValue("1");

  await page.route("**/cart/items/*", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.abort();
  });
  await quantity.press("ArrowUp");
  await expect(quantity).toHaveValue("2");
  await expect(page.getByText("The cart didn't change")).toBeVisible();
  await expect(quantity).toHaveValue("1");
  await page.unroute("**/cart/items/*");

  await quantity.fill("9");
  await expect(page.getByText("You can have at most 5 of one product.")).toBeVisible();
  await expect(quantity).toHaveValue("5");

  await page.getByRole("button", { name: `Remove ${first.title}` }).click();
  await expect(page.getByText("Your cart is empty")).toBeVisible();
  await expect(heading(page, "Your cart")).toBeFocused();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(quantity).toHaveValue("5");
});

test("after a sign-out the old cart is gone before the new one loads", async ({ page }) => {
  await page.goto("/cart");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("dialog").getByRole("listitem").getByRole("button").first().click();
  await expect(page.getByRole("button", { name: /^Account of / })).toBeVisible();
  await fillCart(page, [[first, 1]]);
  await page.reload();
  await expect(cartButton(page)).toHaveAccessibleName("Cart, 1 item");

  await page.getByRole("button", { name: /^Account of / }).click();
  // The new session never gets an answer.
  await page.route("**/auth/me", () => {});
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  await expect(cartButton(page)).toHaveAccessibleName("Cart");
  await expect(page.getByText(first.title)).toBeHidden();
});

test("a double click on Pay sends one payment and creates one order", async ({ page }) => {
  await openCheckout(page, [[first, 1]]);
  await goToReview(page);
  const keys = watchPayments(page);
  // Slow enough to see the button while it works.
  await page.route("**/api/commerce/checkout", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });

  await payButton(page).dblclick();
  await expect(payButton(page)).toBeDisabled();
  await expect(payButton(page)).toHaveAttribute("aria-busy", "true");
  await expectOrder(page);
  expect(keys).toHaveLength(1);
  expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
});

test("retries send the same key until the final answer", async ({ page }) => {
  await openCheckout(page, [[first, 1]]);
  await goToReview(page);
  const keys = watchPayments(page);
  const inProgress = { error: { code: "checkout_in_progress", message: "Still in progress" } };
  let sent = 0;
  await page.route("**/api/commerce/checkout", async (route) => {
    sent++;
    if (sent === 1) {
      // The order is placed, but its answer is lost.
      await route.fetch();
      return route.abort();
    }
    if (sent <= 3) return route.fulfill({ status: 409, json: inProgress });
    return route.continue();
  });

  await payButton(page).click();
  await expectOrder(page);
  expect(keys).toHaveLength(4);
  expect(new Set(keys).size).toBe(1);
});

test("without an answer the page says so, and a reload continues the same payment", async ({
  page,
}) => {
  await openCheckout(page, [[first, 1]]);
  await goToReview(page);
  const keys = watchPayments(page);
  await page.route("**/api/commerce/checkout", (route) => route.abort());
  await payButton(page).click();
  await expect(alert(page)).toContainText("We don't know yet if your order went through");
  // Another address or card would be another payment.
  await expect(page.getByRole("button", { name: /^Change/ })).toHaveCount(0);

  await page.unroute("**/api/commerce/checkout");
  await page.reload();
  await expect(alert(page)).toContainText("We don't know yet");
  await page.getByRole("button", { name: "Try again" }).click();
  await expectOrder(page);
  expect(keys.length).toBeGreaterThan(1);
  expect(new Set(keys).size).toBe(1);
});

test("after a declined card the shopper pays with a new key and the same hold", async ({
  page,
}) => {
  await openCheckout(page, [[first, 1]]);
  let holds = 0;
  page.on("request", (request) => void (isPost(request, "/checkout/holds") && holds++));
  await goToReview(page);
  const keys = watchPayments(page);
  const message = "The card was declined. You are not charged";
  await page.route(
    "**/api/commerce/checkout",
    (route) => route.fulfill({ status: 402, json: { error: { code: "payment_declined", message } } }),
    { times: 1 },
  );
  await payButton(page).click();

  await expect(alert(page)).toContainText("The payment didn't go through");
  await expect(alert(page)).toContainText(message);
  await expect(page.getByLabel("Card number")).toBeVisible();
  await page.getByLabel("Card number").fill("5555 5555 5555 4444");
  await page.getByRole("button", { name: "Continue to review" }).click();
  await expect(page.getByText("Mastercard ending in 4444")).toBeVisible();
  await payButton(page).click();

  await expectOrder(page);
  expect(new Set(keys).size).toBe(2);
  expect(holds).toBe(0);
});

test("a sold-out item stays out of the subtotal and the order, and can be removed", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  const { product: scarce, stock } = await pickScarceProduct(request, browser, baseURL!);
  const rival = await otherShopper(browser, baseURL!);
  try {
    await page.goto("/cart");
    await fillCart(page, [
      [first, 1],
      [scarce, 1],
    ]);
    expect(await rival.hold(scarce.id, 5)).toBe(stock);
    await page.reload();

    const soldOut = page.getByRole("region", { name: "Sold out" });
    await expect(soldOut.getByRole("link", { name: scarce.title })).toBeVisible();
    const summary = page.getByRole("region", { name: "Summary" });
    await expect(summary).toContainText(dollars(Number(first.price)));
    await expect(cartButton(page)).toHaveAccessibleName("Cart, 1 item");

    await page.getByRole("link", { name: "Checkout" }).click();
    const notice = page.getByRole("status").filter({ hasText: "Sold out, so not part" });
    await expect(notice).toContainText(scarce.title);
    await expect(page.getByRole("region", { name: "Your order" })).not.toContainText(scarce.title);

    await notice.getByRole("button", { name: "Remove it from your cart" }).click();
    await expect(notice).toBeHidden();
    await goToReview(page);
    await payButton(page).click();
    await expectOrder(page);
    await expect(page.getByRole("main")).not.toContainText(scarce.title);
  } finally {
    await rival.leave();
  }
});

test("items that sell out at the last moment are named, and the rest goes on", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  const { product: scarce, stock } = await pickScarceProduct(request, browser, baseURL!);
  const rival = await otherShopper(browser, baseURL!);
  try {
    await page.goto("/cart");
    await fillCart(page, [
      [first, 1],
      [scarce, stock],
    ]);
    expect(await rival.hold(scarce.id, 1)).toBe(1);
    await page.goto("/checkout");
    await expect(alert(page)).toContainText("There isn't enough left");
    await expect(alert(page)).toContainText(scarce.title);
    await expect(alert(page)).toContainText(`Only ${stock - 1} left, you want ${stock}`);

    await page.getByRole("button", { name: "Take what is left and continue" }).click();
    const order = page.getByRole("region", { name: "Your order" });
    await expect(order).toContainText(scarce.title);
    await expect(order).toContainText(`Quantity ${stock - 1}`);
  } finally {
    await rival.leave();
  }
});

test("when only sold-out items are left, removing them says that the cart is empty", async ({
  page,
}) => {
  await page.goto("/cart");
  await fillCart(page, [[first, 1]]);
  const short_items = [{ product_id: first.id, requested: 1, available: 0 }];
  await page.route("**/checkout/holds", (route) =>
    route.fulfill({
      status: 409,
      json: { error: { code: "out_of_stock", message: "Not enough", short_items } },
    }),
  );
  await page.goto("/checkout");
  await expect(alert(page)).toContainText("Sold out while you were shopping");

  await page.unroute("**/checkout/holds");
  await page.getByRole("button", { name: "Remove and continue" }).click();
  await expect(page.getByText("There is nothing to check out")).toBeVisible();
});

test("the hold warns in its last minute, and can be renewed when it ends", async ({ page }) => {
  await page.clock.install();
  await openCheckout(page, [[first, 1]]);
  await fillDetails(page);
  await page.getByRole("button", { name: "Continue to payment" }).click();
  const timer = page.getByRole("timer");
  await expect(timer).toHaveAccessibleName(/^(9|10) minutes/);
  await expect(page.getByText("Items on hold for you")).toBeVisible();

  await page.clock.fastForward("09:15");
  await expect(page.getByText("Under a minute left")).toBeVisible();
  await page.clock.fastForward("01:00");
  const dialog = page.getByRole("dialog", { name: "Your items are no longer on hold" });
  await expect(dialog).toBeVisible();
  await expect(timer.or(page.locator("[role=timer]"))).toHaveAttribute("aria-label", /^0 minutes 0/);

  await page.route("**/checkout/holds", (route) => route.abort(), { times: 3 });
  await dialog.getByRole("button", { name: "Reserve again" }).click();
  await page.clock.runFor(5_000);
  await expect(dialog.getByRole("alert")).toContainText("Check your connection");
  await dialog.getByRole("button", { name: "Reserve again" }).click();
  await expect(dialog).toBeHidden();
  // What was filled in is still there.
  await expect(page.getByLabel("Card number")).toBeVisible();
});

test("a hold that ended on the server leads to the same dialog", async ({ page }) => {
  await openCheckout(page, [[first, 1]]);
  await goToReview(page);
  const error = { code: "checkout_not_active", message: "This checkout is over" };
  await page.route(
    "**/api/commerce/checkout",
    (route) => route.fulfill({ status: 409, json: { error } }),
    { times: 1 },
  );
  await payButton(page).click();
  const dialog = page.getByRole("dialog", { name: "Your items are no longer on hold" });
  await dialog.getByRole("button", { name: "Reserve again" }).click();
  await expect(dialog).toBeHidden();
  await payButton(page).click();
  await expectOrder(page);
});

test("backing out gives the stock back; a reload keeps the hold", async ({ page }) => {
  await openCheckout(page, [[first, 1]]);
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") requests.push(new URL(request.url()).pathname);
  });
  await page.reload();
  await expect(page.getByRole("timer")).toBeVisible();
  expect(requests).toEqual([]);

  const canceled = page.waitForResponse(/\/checkout\/[0-9a-f-]{36}\/cancel$/);
  await page.getByRole("link", { name: "Back to cart" }).click();
  expect((await canceled).status()).toBe(204);
  await expect(heading(page, "Your cart")).toBeVisible();

  // The next checkout has the new quantity.
  await page.getByRole("button", { name: `One more of ${first.title}` }).click();
  await page.getByRole("link", { name: "Checkout" }).click();
  await expect(page.getByRole("region", { name: "Your order" })).toContainText("Quantity 2");
});

test("a store that doesn't answer can be tried again", async ({ page }) => {
  await page.goto("/cart");
  await fillCart(page, [[first, 1]]);
  await page.route("**/checkout/holds", (route) => route.abort());
  await page.goto("/checkout");
  await expect(alert(page)).toContainText("Your items aren't on hold yet");
  await page.unroute("**/checkout/holds");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(heading(page, "Where should it go?")).toBeVisible();

  await page.route("**/api/commerce/cart", (route) => route.abort());
  await page.goto("/cart");
  await expect(alert(page)).toContainText("Your cart didn't load");
  await page.unroute("**/api/commerce/cart");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("link", { name: first.title })).toBeVisible();
});

test("on a phone the total comes before the form, and the items before Pay", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await openCheckout(page, [[first, 2]]);
  const main = page.getByRole("main");
  const total = dollars(Number(first.price) * 2);
  await expect(main.getByText("Your order, 2 items")).toContainText(total);
  // The page also has the summary of wide screens, which is hidden here.
  const item = main.getByText(first.title).filter({ visible: true });
  await expect(item).toHaveCount(0);
  await main.getByText("Your order, 2 items").click();
  await expect(item).toHaveCount(1);

  await goToReview(page);
  await expect(item).toHaveCount(1);
  const itemBox = await item.boundingBox();
  const payBox = await payButton(page).boundingBox();
  expect(itemBox!.y).toBeLessThan(payBox!.y);
  // Gives the units back.
  await main.getByRole("link", { name: "Back to cart" }).click();
  await expect(heading(page, "Your cart")).toBeVisible();
});

test("the whole checkout works with only the keyboard", async ({ page }) => {
  await page.goto(`/p/${first.id}`);
  const press = async (name: string | RegExp, role: "button" | "link" = "button") => {
    await tabTo(page, page.getByRole(role, { name, exact: typeof name === "string" }));
    await page.keyboard.press("Enter");
  };
  await expect(cartButton(page)).toHaveAccessibleName("Cart, 0 items");
  await press("Add to cart");
  await expect(drawer(page).getByRole("spinbutton")).toHaveValue("1");

  // Undo is in a message, which the keyboard reaches without leaving the drawer.
  await press(`Remove ${first.title}`);
  await expect(drawer(page).getByText("Your cart is empty")).toBeVisible();
  await press("Undo");
  await expect(drawer(page).getByRole("spinbutton")).toHaveValue("1");
  await press("Checkout", "link");

  await expect(heading(page, "Where should it go?")).toBeFocused();
  const details = {
    "Full name": "Maya Torres",
    Email: "maya@example.com",
    "Street address": "1 Main Street",
    City: "Springfield",
    State: "IL",
    "ZIP code": "62701",
  };
  for (const [label, text] of Object.entries(details)) {
    await tabTo(page, page.getByLabel(label, { exact: true }));
    await page.keyboard.type(text);
  }
  await page.keyboard.press("Enter");

  await expect(heading(page, "How do you want to pay?")).toBeFocused();
  const card = { "Card number": "4242424242424242", Expires: "1234", "Security code": "123" };
  for (const [label, text] of Object.entries(card)) {
    await tabTo(page, page.getByLabel(label, { exact: true }));
    await page.keyboard.type(text);
  }
  await page.keyboard.press("Enter");

  await expect(heading(page, "Is everything right?")).toBeFocused();
  await press(/^Pay \$/);
  await expectOrder(page);
  await expect(heading(page, "Thank you, your order is placed")).toBeFocused();
});

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    // Without motion, axe never measures the contrast of a half faded-in element.
    test.use({ colorScheme: theme, contextOptions: { reducedMotion: "reduce" } });

    test("axe finds nothing in the cart and in every step, which fit on a phone", async ({
      page,
    }) => {
      const check = async (step: string) => {
        const { violations } = await new AxeBuilder({ page }).exclude("nextjs-portal").analyze();
        expect(violations.map(({ id, nodes }) => ({ step, id, html: nodes[0].html }))).toEqual([]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth), step).toBe(375);
      };
      await page.setViewportSize({ width: 375, height: 800 });
      await page.goto("/");
      await fillCart(page, [
        [first, 2],
        [second, 1],
      ]);
      await page.reload();
      await cartButton(page).click();
      await expect(drawer(page).getByRole("spinbutton")).toHaveCount(2);
      await check("drawer");
      await drawer(page).getByRole("link", { name: "View cart" }).click();
      await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
      await check("cart");

      await shortenHold(page, 55);
      await page.getByRole("link", { name: "Checkout" }).click();
      await expect(page.getByText("Under a minute left")).toBeVisible();
      await page.getByRole("button", { name: "Continue to payment" }).click();
      await check("details with errors");
      await page.getByText("Your order, 3 items").click();
      await check("details with the order unfolded");
      await fillDetails(page);
      await page.getByRole("button", { name: "Continue to payment" }).click();
      await page.getByRole("button", { name: "Continue to review" }).click();
      await check("payment with errors");
      await page.getByRole("button", { name: "Fill in the test card" }).click();
      await page.getByRole("button", { name: "Continue to review" }).click();
      await expect(payButton(page)).toBeVisible();
      await check("review");
      await payButton(page).click();
      await expectOrder(page);
      await check("confirmation");
    });
  });
}
