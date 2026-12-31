// What the checkout tests and the screenshots of the checkout share.

import {
  type APIRequestContext,
  type Browser,
  type Locator,
  type Page,
  test,
} from "@playwright/test";

const API = process.env.COMMERCE_API_URL ?? "http://127.0.0.1:8101";
/** The address of the session endpoints, below that of the store. */
export const SESSION_API = "/api/commerce";

export type Product = {
  id: string;
  title: string;
  price: string;
  stock_status: string;
  images: string[];
};

/** Every worker has its own products, so tests at the same time never compete for the same units. */
function isMine({ id }: Product): boolean {
  const { config, parallelIndex } = test.info();
  const sum = [...id].reduce((total, letter) => total + letter.charCodeAt(0), 0);
  return sum % config.workers === parallelIndex;
}

/** The products of this worker in random order. */
async function* randomProducts(request: APIRequestContext): AsyncGenerator<Product> {
  let cursor = "";
  for (;;) {
    const page = await request.get(`${API}/products?limit=100${cursor && `&cursor=${cursor}`}`);
    const { items, next_cursor } = await page.json();
    const shuffled = (items as Product[])
      .filter(isMine)
      .map((item) => ({ item, order: Math.random() }))
      .sort((a, b) => a.order - b.order);
    for (const { item } of shuffled) {
      yield (await (await request.get(`${API}/products/${item.id}`)).json()) as Product;
    }
    if (!next_cursor) throw new Error("No product of the catalog fits");
    cursor = encodeURIComponent(next_cursor);
  }
}

/** Different products with a photo and at least 5 units, the most that a cart takes. */
export async function pickProducts(request: APIRequestContext, count: number): Promise<Product[]> {
  const found: Product[] = [];
  for await (const product of randomProducts(request)) {
    if (product.stock_status === "in_stock" && product.images.length > 0) found.push(product);
    if (found.length === count) break;
  }
  return found;
}

/** Another visitor, who can take units away from the shopper by putting them on hold. */
export async function otherShopper(browser: Browser, baseURL: string) {
  const context = await browser.newContext({ baseURL });
  const api = context.request;
  const checkouts: string[] = [];
  return {
    /** Holds units and returns how many; a product may have fewer than wanted. */
    async hold(productId: string, quantity: number): Promise<number> {
      const added = await api.post(`${SESSION_API}/cart/items`, {
        data: { product_id: productId, quantity },
      });
      if (!added.ok()) return 0;
      const held = await api.post(`${SESSION_API}/checkout/holds`);
      if (!held.ok()) return 0;
      checkouts.push((await held.json()).checkout_id);
      return (await added.json()).quantity;
    },
    async release() {
      for (const id of checkouts) await api.post(`${SESSION_API}/checkout/${id}/cancel`);
      checkouts.length = 0;
    },
    async leave() {
      await this.release();
      await context.close();
    },
  };
}

/** A product with 2 to 4 units, and how many. */
export async function pickScarceProduct(
  request: APIRequestContext,
  browser: Browser,
  baseURL: string,
): Promise<{ product: Product; stock: number }> {
  for await (const product of randomProducts(request)) {
    if (product.stock_status !== "low_stock") continue;
    const buyer = await otherShopper(browser, baseURL);
    const stock = await buyer.hold(product.id, 5);
    await buyer.leave();
    if (stock >= 2) return { product, stock };
  }
  throw new Error("No scarce product");
}

/** Fills the cart of the visitor of this page without the UI. */
export async function fillCart(page: Page, items: [Product, number][]) {
  // These requests do not wait for /auth/me, as those of the store do. Sent before its answer, they
  // would start a second session, and the page would show the empty cart of the other one.
  await page.getByRole("banner").getByRole("link", { name: /^Cart, / }).waitFor();
  for (const [{ id }, quantity] of items) {
    const answer = await page.request.post(`${SESSION_API}/cart/items`, {
      data: { product_id: id, quantity },
    });
    if (!answer.ok()) throw new Error(`Could not fill the cart: ${await answer.text()}`);
  }
}

export async function fillDetails(page: Page) {
  // Exact, because the buttons of an "Etekcity" product also have "city" in their label.
  const field = (label: string) => page.getByLabel(label, { exact: true });
  await field("Full name").fill("Maya Torres");
  await field("Email").fill("maya@example.com");
  await field("Street address").fill("1 Main Street");
  await field("City").fill("Springfield");
  await field("State").fill("Illinois");
  await field("ZIP code").fill("62701");
}

/** From the first step to the last one. */
export async function goToReview(page: Page) {
  await fillDetails(page);
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await page.getByRole("button", { name: "Fill in the test card" }).click();
  await page.getByRole("button", { name: "Continue to review" }).click();
  await payButton(page).waitFor();
}

export const payButton = (page: Page) => page.getByRole("button", { name: /^Pay \$/ });

/** Makes the next hold end in so many seconds; the server keeps it for its normal time. */
export async function shortenHold(page: Page, seconds: number) {
  await page.route("**/checkout/holds", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    if (body.expires_at) {
      const sent = Date.parse(response.headers().date);
      body.expires_at = new Date(sent + (seconds + 1) * 1000).toISOString();
    }
    await route.fulfill({ response, json: body });
  });
}

/** Presses Tab until the element has the focus, as a shopper without a mouse does. */
export async function tabTo(page: Page, target: Locator, limit = 60) {
  for (let presses = 0; presses < limit; presses++) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((element) => element === document.activeElement)) return;
  }
  throw new Error(`${target} did not get the focus after ${limit} presses of Tab`);
}
