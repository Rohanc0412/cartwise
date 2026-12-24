import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page, test } from "@playwright/test";

// Needs commerce-api with a catalog. The names and ids come from it, so any catalog works.
const API = process.env.COMMERCE_API_URL ?? "http://127.0.0.1:8101";

type Category = { id: number; name: string; product_count: number; children: Category[] };
let category: Category;
let productId: string;

test.beforeAll(async ({ request }) => {
  const { items } = (await (await request.get(`${API}/categories`)).json()) as { items: Category[] };
  // The one that the home page shows first.
  category = items
    .flatMap(({ children }) => children)
    .sort((a, b) => b.product_count - a.product_count)[0];
  const products = await (await request.get(`${API}/products?limit=1`)).json();
  productId = products.items[0].id;
});

test.beforeEach(async ({ page }) => {
  // No photo host is reached. Next.js loads remote photos on the server, so also stop the requests
  // that ask it for one.
  await page.route(
    (url) =>
      !["localhost", "127.0.0.1"].includes(url.hostname) ||
      (url.pathname === "/_next/image" && /^https?:/.test(url.searchParams.get("url") ?? "")),
    (route) => route.abort(),
  );
});

/** Presses Tab until the element has the focus, as a shopper without a mouse does. */
async function tabTo(page: Page, target: Locator, limit = 60) {
  for (let presses = 0; presses < limit; presses++) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((element) => element === document.activeElement)) return;
  }
  throw new Error(`${target} did not get the focus after ${limit} presses of Tab`);
}

async function openCategory(page: Page, query = "") {
  await page.goto(`/c/${category.id}${query}`);
  await expect(page.getByRole("heading", { level: 1, name: category.name })).toBeVisible();
  await expect(cards(page).first()).toBeVisible();
}

const cards = (page: Page) => page.getByRole("main").getByRole("article");

function hrefs(page: Page) {
  return cards(page)
    .getByRole("link")
    .evaluateAll((links) => links.map((link) => link.getAttribute("href")!));
}

/** The ids that the API lists for the category, in order. */
async function expected(page: Page, sort: string, count: number) {
  const url = `${API}/products?category_id=${category.id}&sort=${sort}&limit=${count}`;
  const { items } = await (await page.request.get(url)).json();
  return items.map(({ id }: { id: string }) => `/p/${id}`);
}

test("home, category and product work with only the keyboard", async ({ page }) => {
  await page.goto("/");
  const main = page.getByRole("main");
  const tile = main.getByRole("link", { name: category.name, exact: true });
  await expect(tile).toBeVisible();

  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(main).toBeFocused();

  await tabTo(page, tile);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: category.name })).toBeVisible();

  const first = cards(page).first().getByRole("link");
  await expect(first).toBeVisible();
  const title = (await first.textContent())!;
  await tabTo(page, first);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/p\/\w+$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);

  const quantity = page.getByRole("spinbutton", { name: "Quantity" });
  await tabTo(page, quantity);
  await page.keyboard.press("ArrowUp");
  await expect(quantity).toHaveValue("2");
});

test("the arrow keys move through the photos", async ({ page, request }) => {
  // The first of the popular products with several photos
  const { items } = await (await request.get(`${API}/products?limit=20`)).json();
  let id;
  for (const item of items) {
    const { images } = await (await request.get(`${API}/products/${item.id}`)).json();
    if (images.length > 2) {
      id = item.id;
      break;
    }
  }
  await page.goto(`/p/${id}`);

  await page.getByRole("tab", { name: /^Photo 1 of/ }).focus();
  await page.keyboard.press("ArrowRight");

  await expect(page.getByRole("tab", { name: /^Photo 2 of/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /^Photo 2 of/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

test("the sort is in the URL and the products follow it", async ({ page }) => {
  await openCategory(page);
  expect(await hrefs(page)).toEqual(await expected(page, "popularity", 24));

  await page.getByRole("combobox", { name: "Sort by" }).click();
  await page.getByRole("option", { name: "Price, low to high" }).click();
  await expect(page).toHaveURL(/\?sort=price_asc$/);
  const cheapest = await expected(page, "price_asc", 24);
  await expect.poll(() => hrefs(page)).toEqual(cheapest);

  await page.reload();
  await expect(page.getByRole("combobox", { name: "Sort by" })).toHaveText("Price, low to high");
  await expect.poll(() => hrefs(page)).toEqual(cheapest);

  await page.goBack();
  const popular = await expected(page, "popularity", 24);
  await expect.poll(() => hrefs(page)).toEqual(popular);
});

test("Load more adds the next products without repeats or gaps", async ({ page }) => {
  await openCategory(page, "?sort=price_asc");
  const more = page.getByRole("button", { name: "Load more products" });

  await more.click();
  await expect(cards(page)).toHaveCount(48);
  await more.click();
  await expect(cards(page)).toHaveCount(72);

  const shown = await hrefs(page);
  expect(new Set(shown).size).toBe(72);
  expect(shown).toEqual(await expected(page, "price_asc", 72));
});

test("Load more can be tried again after an error", async ({ page }) => {
  await openCategory(page);
  await page.route(`${API}/products?*`, (route) => route.abort());
  await page.getByRole("button", { name: "Load more products" }).click();
  await expect(page.getByText("More products didn't load")).toBeVisible();

  await page.unroute(`${API}/products?*`);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(cards(page)).toHaveCount(48);
});

test("a wrong or missing slug redirects for good, and an unknown category is not found", async ({
  page,
  request,
}) => {
  for (const wrong of [`${category.id}`, `${category.id}-wrong`]) {
    const response = await request.get(`/c/${wrong}?sort=rating`, { maxRedirects: 0 });
    expect(response.status()).toBe(308);
    expect(response.headers().location).toMatch(
      new RegExp(`/c/${category.id}-[a-z0-9-]+\\?sort=rating$`),
    );
  }

  const missing = await page.goto("/c/2000000000-nothing");
  expect(missing?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "We don't have that category" })).toBeVisible();
});

test("an unknown product is not found", async ({ page }) => {
  const response = await page.goto("/p/NOTHING");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "We don't have that product" })).toBeVisible();
});

test("a saved theme stays on the 404 pages", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.addInitScript(() => localStorage.setItem("theme", "dark"));
  for (const path of ["/p/NOTHING", "/c/2000000000-nothing"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    // Loaded in the browser, so React has finished with <html>.
    await expect(page.getByRole("button", { name: "Categories", exact: true })).toBeEnabled();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  }
});

test("the menu loads a deeper level only when it is opened", async ({ page }) => {
  // A set, because React mounts everything twice in development and so repeats the request.
  const loaded = new Set<string>();
  page.on("request", (sent) => {
    if (sent.url().startsWith(`${API}/categories`)) loaded.add(sent.url());
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Categories", exact: true }).click();
  const open = page.getByRole("button", { name: `Categories in ${category.name}` });
  await expect(open).toBeVisible();
  expect(loaded.size).toBe(0);

  await open.click();
  await expect.poll(() => loaded.size).toBe(1);
  expect([...loaded][0]).toContain(`parent_id=${category.id}`);

  const menu = page.getByRole("navigation", { name: "Categories" });
  await menu.getByRole("link", { name: category.name, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: category.name })).toBeVisible();
  await expect(menu).toBeHidden();
});

test("a photo that can't load leaves a placeholder of the same size", async ({ page }) => {
  await openCategory(page);
  const card = cards(page).first();
  await expect(card.getByText("No photo")).toBeVisible();
  const box = (await card.getByText("No photo").locator("..").boundingBox())!;
  expect(Math.abs(box.width - box.height)).toBeLessThan(1);
});

test("no page is wider than a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  for (const path of ["/", `/c/${category.id}`, `/p/${productId}`]) {
    await page.goto(path, { waitUntil: "networkidle" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth), path).toBe(375);
  }
});

test("reviews can be filtered by stars", async ({ page }) => {
  await page.goto(`/p/${productId}`);
  await page.getByRole("combobox", { name: "Show" }).click();
  await page.getByRole("option", { name: "1 star" }).click();

  const reviews = page.getByRole("region", { name: "Reviews" }).getByRole("article");
  await expect(reviews.first().getByRole("img", { name: "Rated 1 out of 5" })).toBeVisible();
  const ratings = reviews.getByRole("img");
  for (const rating of await ratings.all()) {
    await expect(rating).toHaveAccessibleName("Rated 1 out of 5");
  }
});

test("the product page describes itself to search engines and link previews", async ({ request }) => {
  const product = await (await request.get(`${API}/products/${productId}`)).json();
  // Next.js puts the tags into the head for programs that do not run scripts.
  const headers = { "User-Agent": "facebookexternalhit/1.1" };
  const html = await (await request.get(`/p/${productId}`, { headers })).text();
  const head = html.slice(0, html.indexOf("</head>"));

  expect(head).toMatch(/<title>[^<]+ – Cartwise<\/title>/);
  expect(head).toMatch(/<meta name="description" content="[^"]+"/);
  expect(head).toMatch(/<meta property="og:title" content="[^"]+"/);
  expect(head).toContain(`<meta property="og:image" content="${product.images[0]}"`);
});

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    // Without motion, axe never measures the contrast of a half faded-in element.
    test.use({ colorScheme: theme, contextOptions: { reducedMotion: "reduce" } });

    test("axe finds nothing on the home, category and product pages", async ({ page }) => {
      const pages = ["/", `/c/${category.id}`, `/p/${productId}`];
      for (const path of pages) {
        await page.goto(path, { waitUntil: "networkidle" });
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        const { violations } = await new AxeBuilder({ page }).exclude("nextjs-portal").analyze();
        expect(violations.map(({ id, nodes }) => ({ path, id, html: nodes[0].html }))).toEqual([]);
      }
    });

    test("axe finds nothing in the open menu", async ({ page }) => {
      await page.goto("/");
      for (const [width, name] of [
        [1280, "Categories"],
        [375, "Menu"],
      ] as const) {
        await page.setViewportSize({ width, height: 800 });
        await page.getByRole("button", { name, exact: true }).click();
        await expect(page.getByRole("dialog", { name: "Categories" })).toBeVisible();
        const { violations } = await new AxeBuilder({ page }).include("[role=dialog]").analyze();
        expect(violations.map(({ id, nodes }) => ({ id, html: nodes[0].html }))).toEqual([]);
        await page.keyboard.press("Escape");
        await expect(page.getByRole("dialog")).toBeHidden();
      }
    });
  });
}
