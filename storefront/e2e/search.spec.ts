import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

// Needs both APIs with a catalog and its embeddings. What the tests search for comes from the
// catalog, so any catalog works.
const COMMERCE_API = process.env.COMMERCE_API_URL ?? "http://127.0.0.1:8101";
const SEARCH_API = process.env.SEARCH_API_URL ?? "http://127.0.0.1:8102";

type Named = { id: number; name: string; count: number };
type Results = {
  items: { id: string; price: string }[];
  total: number;
  sort_depth: number | null;
  facets: { categories: Named[]; brands: Named[] };
};

let word: string;
let brand: Named;
let category: Named;

async function search(page: Pick<Page, "request">, params: Record<string, string | number>) {
  const query = new URLSearchParams(
    Object.entries(params).map(([name, value]) => [name, String(value)]),
  );
  return (await (await page.request.get(`${SEARCH_API}/search?${query}`)).json()) as Results;
}

test.beforeAll(async ({ request }) => {
  const products = await (await request.get(`${COMMERCE_API}/products?limit=20`)).json();
  const titles: string = products.items.map(({ title }: { title: string }) => title).join(" ");
  word = /[a-z]{6,}/i.exec(titles)![0].toLowerCase();
  const { facets } = await search({ request } as Page, { q: word });
  brand = facets.brands[0];
  category = facets.categories.at(-1)!;
});

test.beforeEach(async ({ page }) => {
  // No photo host is reached, as in browse.spec.ts.
  await page.route(
    (url) =>
      !["localhost", "127.0.0.1"].includes(url.hostname) ||
      (url.pathname === "/_next/image" && /^https?:/.test(url.searchParams.get("url") ?? "")),
    (route) => route.abort(),
  );
});

const main = (page: Page) => page.getByRole("main");
const cards = (page: Page) => main(page).getByRole("article");
const filters = (page: Page) => page.getByRole("region", { name: "Filters" });
const chips = (page: Page) => page.getByRole("button", { name: /^Remove filter: / });
const field = (page: Page) => main(page).getByRole("searchbox", { name: "Search products" });
const palette = (page: Page) => page.getByRole("dialog", { name: "Search the store" });

/** The first links of the grid; how many rows are on the page depends on the screen. */
function hrefs(page: Page, count = 8) {
  return cards(page)
    .getByRole("link")
    .evaluateAll(
      (links, length) => links.slice(0, length).map((link) => link.getAttribute("href")!),
      count,
    );
}

const links = ({ items }: Results, count = 8) => items.slice(0, count).map(({ id }) => `/p/${id}`);

/**
 * Moves through the history like the browser's buttons. page.goBack also waits for a page load, and
 * fails when Next.js loads something for the page at the same time.
 */
function go(page: Page, steps: 1 | -1) {
  // Not inside the call, which a page load would interrupt.
  return page.evaluate((delta) => void setTimeout(() => history.go(delta)), steps);
}

/** Waits until React answers, so that no typed letter is lost. */
async function openSearch(page: Page, query: string) {
  await page.goto(`/search${query}`, { waitUntil: "networkidle" });
}

test("a typed query and two filters are the same view after a reload, and going back undoes them", async ({
  page,
}) => {
  await openSearch(page, "");
  await field(page).pressSequentially(word, { delay: 30 });
  await expect(page).toHaveURL(`/search?q=${word}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Results for “${word}”`);
  const all = links(await search(page, { q: word }));
  await expect.poll(() => hrefs(page)).toEqual(all);

  await filters(page).getByRole("button", { name: brand.name }).first().click();
  await expect(page).toHaveURL(new RegExp(`brand=${brand.id}`));
  await filters(page).getByRole("button", { name: "2 stars and up" }).click();
  await expect(page).toHaveURL(`/search?q=${word}&brand=${brand.id}&rating=2`);
  const filtered = links(await search(page, { q: word, brand_id: brand.id, min_rating: 2 }));
  await expect.poll(() => hrefs(page)).toEqual(filtered);
  await expect(chips(page)).toHaveCount(2);
  const status = await main(page).getByRole("status").first().textContent();

  await page.reload({ waitUntil: "networkidle" });
  await expect(field(page)).toHaveValue(word);
  await expect(chips(page)).toHaveCount(2);
  await expect(
    filters(page).getByRole("button", { name: "2 stars and up", pressed: true }),
  ).toBeVisible();
  await expect(main(page).getByRole("status").first()).toHaveText(status!);
  await expect.poll(() => hrefs(page)).toEqual(filtered);

  await go(page, -1);
  await expect(chips(page)).toHaveCount(1);
  // After a reload, Next.js asks the server for the first step back. A second step in the middle of
  // that loads the whole document: the view is right, but the test loses its page.
  await page.waitForTimeout(1000);
  await go(page, -1);
  await expect(chips(page)).toHaveCount(0);
  await expect.poll(() => hrefs(page)).toEqual(all);
  await go(page, 1);
  await expect(chips(page)).toHaveCount(1);
});

test("the server sends the first page", async ({ request }) => {
  const html = await (await request.get(`/search?q=${word}`)).text();
  const { items } = await search({ request } as Page, { q: word });

  for (const { id } of items) expect(html).toContain(`href="/p/${id}"`);
});

test("the last results stay, dimmed, until the next ones arrive", async ({ page }) => {
  await openSearch(page, `?q=${word}`);
  const before = await hrefs(page);
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(`${SEARCH_API}/search?*`, async (route) => {
    await held;
    await route.continue();
  });

  await field(page).fill("tape");
  await expect(page).toHaveURL("/search?q=tape");
  await expect(page.locator("[data-virtual-list]")).toHaveAttribute("aria-busy", "true");
  expect(await hrefs(page)).toEqual(before);

  answer();
  const after = links(await search(page, { q: "tape" }));
  await expect.poll(() => hrefs(page)).toEqual(after);
  await expect(page.locator("[data-virtual-list]")).toHaveAttribute("aria-busy", "false");
});

test("a second step back while the first one still loads shows the right search", async ({
  page,
}) => {
  await openSearch(page, `?q=${word}`);
  await filters(page).getByRole("button", { name: "4 stars and up" }).click();
  await expect(chips(page)).toHaveCount(1);
  await filters(page).getByRole("button", { name: brand.name }).first().click();
  await expect(chips(page)).toHaveCount(2);
  await page.reload({ waitUntil: "networkidle" });
  let loading = 0;
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/_rsc=/, async (route) => {
    loading += 1;
    await held;
    await route.continue();
  });

  await go(page, -1);
  await expect(chips(page)).toHaveCount(1);
  await expect.poll(() => loading).toBeGreaterThan(0);
  await go(page, -1);
  await expect(page).toHaveURL(`/search?q=${word}`);
  await expect(chips(page)).toHaveCount(0);
  answer();
  await page.waitForLoadState("networkidle");
  await expect(chips(page)).toHaveCount(0);
  await expect(page).toHaveURL(`/search?q=${word}`);
});

test("typing makes one entry in the history", async ({ page }) => {
  await openSearch(page, `?q=${word}`);
  await field(page).fill("tap");
  await expect(page).toHaveURL("/search?q=tap");
  await field(page).fill("tape");
  await expect(page).toHaveURL("/search?q=tape");

  await go(page, -1);
  await expect(page).toHaveURL(`/search?q=${word}`);
  await expect(field(page)).toHaveValue(word);
});

test("the sort orders the results and stays in the URL", async ({ page }) => {
  await openSearch(page, `?q=${word}`);
  const { sort_depth: depth } = await search(page, { q: word, sort: "price_asc" });
  test.skip(depth === null || depth > 100, "the catalog is too small, or one page can't hold them");
  const note = main(page).getByText(`Showing the ${depth} best matches, sorted by price`);
  await expect(note).toBeHidden();
  await page.getByRole("combobox", { name: "Sort by" }).click();
  await page.getByRole("option", { name: "Price, low to high" }).click();

  await expect(page).toHaveURL(`/search?q=${word}&sort=price_asc`);
  await expect(note).toBeVisible();
  const sorted = await search(page, { q: word, sort: "price_asc", limit: 100 });
  await expect.poll(() => hrefs(page)).toEqual(links(sorted));
  // Only the best matches, in another order, and the page counts no others.
  expect(sorted.total).toBe(depth);
  await expect(main(page).getByRole("status").first()).toHaveText(`${depth} results`);
  const best = await search(page, { q: word, limit: depth! });
  const ids = ({ items }: Results) => items.map(({ id }) => id).sort();
  expect(ids(sorted)).toEqual(ids(best));
  const prices = sorted.items.map(({ price }) => Number(price));
  expect(prices).toEqual(prices.toSorted((a, b) => a - b));

  await page.reload();
  await expect(page.getByRole("combobox", { name: "Sort by" })).toHaveText("Price, low to high");
  await expect(note).toBeVisible();
});

test("the note about the sort has the number of the API, and only when matches are left out", async ({
  page,
}) => {
  const results = await search(page, { q: word, sort: "rating" });
  let depth: number | null = 7;
  await page.route(`${SEARCH_API}/search?*`, (route) =>
    route.fulfill({ json: { ...results, total: 7, sort_depth: depth } }),
  );
  await openSearch(page, "?sort=rating");
  await field(page).fill("anything");
  const note = main(page).getByText(/^Showing the/);
  await expect(note).toHaveText("Showing the 7 best matches, sorted by rating");

  depth = null;
  await field(page).fill("something");
  await expect(note).toBeHidden();
  await expect(cards(page).first()).toBeVisible();
});

test("an active category that is not among the facets can be seen and removed", async ({ page }) => {
  // The chosen category is always counted, unless no product of it fits: so take one with none.
  const { items } = (await (
    await page.request.get(`${COMMERCE_API}/categories?depth=0`)
  ).json()) as { items: { id: number; name: string }[] };
  const listed = await search(page, { q: word, mode: "keyword" });
  type Node = { id: number; name: string; children?: Node[] };
  const everything = (nodes: Node[]): Node[] =>
    nodes.flatMap((node) => [node, ...everything(node.children ?? [])]);
  const other = everything(items).find(
    ({ id }) => !listed.facets.categories.some((facet) => facet.id === id),
  )!;

  await openSearch(page, `?q=${word}&category=${other.id}&mode=keyword`);
  await expect(
    filters(page).getByRole("button", { name: other.name, pressed: true }).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: `Remove filter: ${other.name}` }).click();
  await expect(page).toHaveURL(`/search?q=${word}&mode=keyword`);
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
});

test("only the rows near the screen are on the page, and the URL follows the scrolling", async ({
  page,
}) => {
  const { total } = await search(page, { q: word });
  test.skip(total < 300, "the catalog is too small");
  await openSearch(page, `?q=${word}`);
  const list = page.locator("[data-virtual-list]");

  for (let step = 0; step < 12; step++) {
    await page.mouse.wheel(0, 1500);
    await page.waitForTimeout(50);
  }
  await expect(page).toHaveURL(/&page=\d+$/);
  const inView = () =>
    cards(page)
      .getByRole("link")
      .evaluateAll((all) =>
        all
          .filter((link) => {
            const { top, bottom } = link.getBoundingClientRect();
            return top >= 0 && bottom <= window.innerHeight;
          })
          .map((link) => link.getAttribute("href")!),
      );
  // The wheel scrolls smoothly, so wait until nothing moves and the URL has the last page.
  const place = async () => `${page.url()} ${await page.evaluate(() => window.scrollY)}`;
  await expect(async () => {
    const before = await place();
    await page.waitForTimeout(500);
    expect(await place()).toBe(before);
    expect((await inView()).length).toBeGreaterThan(0);
  }).toPass();
  expect(await list.getByRole("listitem").count()).toBeLessThan(60);

  // Reloading, and coming back from a product, returns to the same place.
  const number = Number(new URL(page.url()).searchParams.get("page"));
  expect(number).toBeGreaterThan(2);
  const [target] = await inView();
  /** How far the product is from its place on the screen before, in pixels. */
  const topOf = async () => (await list.locator(`a[href="${target}"]`).boundingBox())?.y ?? Infinity;
  const before = await topOf();
  const moved = async () => Math.abs((await topOf()) - before);
  await page.reload({ waitUntil: "networkidle" });
  await expect.poll(moved).toBeLessThan(8);

  await page.locator(`[data-virtual-list] a[href="${target}"]`).click();
  await expect(page).toHaveURL(target);
  await go(page, -1);
  await expect(page).toHaveURL(new RegExp(`page=${number}$`));
  await expect.poll(moved).toBeLessThan(8);

  // The last product can be reached too.
  await page.keyboard.press("End");
  await expect(list.locator(`[aria-posinset="${total}"] article`)).toBeVisible();
});

test("a link to a later page opens there", async ({ page }) => {
  const { total } = await search(page, { q: word });
  test.skip(total < 150, "the catalog is too small");
  await openSearch(page, `?q=${word}&page=4`);
  const [first] = links(await search(page, { q: word, limit: 24, offset: 72 }));

  await expect(cards(page).locator(`a[href="${first}"]`)).toBeInViewport();
  await expect(page).toHaveURL(`/search?q=${word}&page=4`);
});

test("a total at the limit of the search says that there may be more", async ({ page }) => {
  const results = { ...(await search(page, { q: word })), total: 1000 };
  await page.route(`${SEARCH_API}/search?*`, (route) => route.fulfill({ json: results }));
  await openSearch(page, "");
  await field(page).fill("anything");

  await expect(main(page).getByRole("status").first()).toHaveText("1,000+ results");
});

test("without results, the page offers a spelling, fewer filters and the default search", async ({
  page,
}) => {
  const typo = word.slice(0, 3) + word.slice(4);
  await page.route(`${SEARCH_API}/autocomplete?*`, (route) =>
    route.fulfill({ json: [{ type: "product", label: `A ${word} for you`, url: "/p/1" }] }),
  );
  await openSearch(page, `?q=${typo}zz&max_price=0.01&mode=keyword`);
  await expect(page.getByText(`No results for “${typo}zz”`)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Popular categories" })).toBeVisible();

  await page.getByRole("button", { name: "Remove the filters" }).click();
  await expect(page).toHaveURL(`/search?q=${typo}zz&mode=keyword`);
  await page.getByRole("button", { name: "Use the default search" }).click();
  await expect(page).toHaveURL(`/search?q=${typo}zz`);
  await expect(cards(page).first()).toBeVisible();

  await openSearch(page, `?q=${typo}&max_price=0.01&mode=keyword`);
  await page.getByRole("button", { name: word, exact: true }).click();
  await expect(field(page)).toHaveValue(word);
});

test("a search that fails can be tried again", async ({ page }) => {
  await openSearch(page, `?q=${word}`);
  await page.route(`${SEARCH_API}/search?*`, (route) => route.abort());
  await field(page).fill("tape");
  await expect(page.getByText("The results didn't load")).toBeVisible();

  await page.unroute(`${SEARCH_API}/search?*`);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(cards(page).first()).toBeVisible();
});

test("on a phone, filters wait for Apply", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await openSearch(page, `?q=${word}`);
  // The badge of the Next.js dev tools lies on the Apply button.
  await page.addStyleTag({ content: "nextjs-portal { display: none }" });
  await page.getByRole("button", { name: "Filters" }).click();
  const sheet = page.getByRole("dialog", { name: "Filters" });
  await sheet.getByRole("button", { name: "2 stars and up" }).click();
  await expect(
    sheet.getByRole("button", { name: "2 stars and up", pressed: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(`/search?q=${word}`);

  await sheet.getByRole("button", { name: "Apply" }).click();
  await expect(sheet).toBeHidden();
  await expect(page).toHaveURL(`/search?q=${word}&rating=2`);
  await expect(page.getByRole("button", { name: "Filters , 1 active" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
});

test("the palette works with only the keyboard", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await page.keyboard.press("Control+k");
  const input = palette(page).getByRole("combobox", { name: "Search products" });
  await expect(input).toBeFocused();
  await expect(input).toHaveAttribute("aria-expanded", "true");

  await page.keyboard.press("Escape");
  await expect(palette(page)).toBeHidden();
  await page.keyboard.press("Meta+k");
  await expect(input).toBeFocused();

  await page.keyboard.type(category.name.slice(0, 20));
  const options = palette(page).getByRole("option");
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await expect(options.first()).toContainText("Search for");
  await expect(options.nth(1)).toBeVisible();

  // The focus stays in the input, which points at the highlighted option.
  await page.keyboard.press("ArrowDown");
  await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(input).toBeFocused();
  await expect(input).toHaveAttribute(
    "aria-activedescendant",
    (await options.nth(1).getAttribute("id"))!,
  );
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(options.last()).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");

  await page.keyboard.press("Enter");
  await expect(palette(page)).toBeHidden();
  await expect(page).toHaveURL(/\/(p|c)\/|\/search\?q=.+&brand=/);

  await page.keyboard.press("Control+k");
  await page.keyboard.type(word);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`/search?q=${word}`);
  await expect(cards(page).first()).toBeVisible();
});

test("the header box opens the same suggestions and does not trap the focus", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  const box = page.getByRole("banner").getByRole("combobox", { name: "Search products" });
  await box.focus();
  const list = page.getByRole("listbox", { name: "Suggestions" });
  await expect(list.getByRole("group", { name: "Popular categories" })).toBeVisible();

  await page.keyboard.type(word);
  await expect(list.getByRole("group", { name: "Products" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(list).toBeHidden();
  await expect(box).toHaveValue(word);
  await page.keyboard.press("ArrowDown");
  await expect(list).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(list).toBeHidden();

  await box.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`/search?q=${word}`);
});

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    // Without motion, axe never measures the contrast of a half faded-in element.
    test.use({ colorScheme: theme, contextOptions: { reducedMotion: "reduce" } });

    async function expectAccessible(page: Page, what: string) {
      const { violations } = await new AxeBuilder({ page }).exclude("nextjs-portal").analyze();
      expect(
        violations.map(({ id, nodes }) => ({ what, id, html: nodes[0].html })),
      ).toEqual([]);
    }

    test("axe finds nothing on the search page", async ({ page }) => {
      for (const query of [
        "",
        `?q=${word}`,
        `?q=${word}&brand=${brand.id}&rating=2&mode=keyword`,
        `?q=${word}&max_price=0.01&mode=keyword`,
      ]) {
        await openSearch(page, query);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        await expectAccessible(page, query);
      }
    });

    test("axe finds nothing in the palette, the header list and the filter sheet", async ({
      page,
    }) => {
      await page.goto("/", { waitUntil: "networkidle" });
      await page.getByRole("banner").getByRole("combobox", { name: "Search products" }).focus();
      await page.keyboard.type(word);
      await expect(page.getByRole("option").nth(1)).toBeVisible();
      await expectAccessible(page, "header");
      await page.keyboard.press("Escape");

      await page.keyboard.press("Control+k");
      await page.keyboard.type(word);
      await expect(palette(page).getByRole("option").nth(1)).toBeVisible();
      await expectAccessible(page, "palette");

      await page.setViewportSize({ width: 375, height: 800 });
      await openSearch(page, `?q=${word}&rating=2`);
      await page.getByRole("button", { name: "Filters" }).click();
      await expect(page.getByRole("dialog", { name: "Filters" })).toBeVisible();
      await expectAccessible(page, "filters");
    });
  });
}
