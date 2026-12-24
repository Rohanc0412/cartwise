import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const THEMES = ["light", "dark"] as const;

async function expectAccessible(page: Page, part = "html") {
  const { violations } = await new AxeBuilder({ page })
    .include(part)
    .exclude("nextjs-portal")
    .analyze();
  const bad = violations
    .filter(({ impact }) => impact === "serious" || impact === "critical")
    .map(({ id, nodes }) => ({ id, nodes: nodes.map((node) => node.failureSummary + node.html) }));
  expect(bad).toEqual([]);
}

function background(page: Page) {
  return page.evaluate(() => getComputedStyle(document.body).backgroundColor);
}

for (const theme of THEMES) {
  test.describe(`${theme} theme`, () => {
    // Without motion, axe never measures the contrast of a half faded-in element.
    test.use({ colorScheme: theme, contextOptions: { reducedMotion: "reduce" } });

    test("/design has no serious or critical axe violations", async ({ page }) => {
      await page.goto("/design");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

      await expectAccessible(page);
    });

    test("open overlays have no serious or critical axe violations", async ({ page }) => {
      await page.goto("/design");

      await page.getByRole("combobox", { name: "Sort by" }).click();
      await expect(page.getByRole("listbox")).toBeVisible();
      // Radix hides the page behind the open list and keeps the focus in the list. Axe accepts
      // that only for dialogs, so check just the list.
      await expectAccessible(page, "[role=listbox]");
      await page.keyboard.press("Escape");

      for (const [button, title] of [
        ["Right", "Your cart"],
        ["Open dialog", "Empty your cart?"],
      ]) {
        const trigger = page.getByRole("button", { name: button, exact: true });
        await trigger.click();
        await expect(page.getByRole("dialog", { name: title })).toBeVisible();
        await expectAccessible(page);
        await page.keyboard.press("Escape");
        await expect(trigger).toBeFocused();
      }

      for (const name of ["Success with action", "Error"]) {
        await page.getByRole("button", { name, exact: true }).click();
      }
      await expect(page.getByText("The cart didn't update")).toBeVisible();
      await expectAccessible(page);
    });
  });
}

test("the theme follows the system until the shopper picks one", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/design");
  const light = await background(page);
  await page.emulateMedia({ colorScheme: "dark" });
  const dark = await background(page);
  expect(dark).not.toBe(light);

  await page.getByRole("radio", { name: "Light" }).check();
  expect(await background(page)).toBe(light);

  await page.getByRole("radio", { name: "System" }).check();
  expect(await background(page)).toBe(dark);
});

test("a saved theme is there before the page is drawn", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/design");
  await page.getByRole("radio", { name: "Dark" }).check();
  const dark = await background(page);

  // Without the scripts of React only the inline script can set the theme.
  await page.route("**/*.js*", (route) => route.abort());
  await page.reload({ waitUntil: "commit" });
  await page.waitForFunction(() => document.body);

  expect(await background(page)).toBe(dark);
});

test("a loading button ignores clicks and keeps the focus", async ({ page }) => {
  await page.goto("/design");
  const retry = page.getByRole("button", { name: "Try again" }).first();
  await retry.click();

  await expect(retry).toHaveAttribute("aria-busy", "true");
  await expect(retry).toBeFocused();
  await expect(retry).not.toHaveAttribute("aria-busy", "true", { timeout: 4000 });
});

test("/design needs no internet and shows a placeholder for a broken photo", async ({ page }) => {
  const outside: string[] = [];
  // Next.js loads remote photos on the server, so also look at the address inside its image URLs.
  page.on("request", (request) => {
    const url = decodeURIComponent(request.url());
    if (/https?:\/\/(?!localhost[:/])/.test(url)) outside.push(url);
  });
  await page.goto("/design");

  const card = page.getByRole("listitem").filter({ hasText: "broken photo" });
  await card.scrollIntoViewIfNeeded();
  await expect(card.getByText("No photo")).toBeVisible();
  await expect(card.getByRole("img", { name: "Safety Goggles" })).toHaveCount(0);
  expect(outside).toEqual([]);

  // A font that the server couldn't get is missing here, and the page shows a system font.
  const [wanted, loaded] = await page.evaluate(async () => {
    await document.fonts.ready;
    const first = (element: Element) =>
      getComputedStyle(element).fontFamily.split(",")[0].replaceAll('"', "");
    return [
      [document.body, document.querySelector("h1")!].map(first),
      [...document.fonts].filter(({ status }) => status === "loaded").map(({ family }) => family),
    ];
  });
  expect(loaded).toEqual(expect.arrayContaining(wanted));
});

test("the page also works at 127.0.0.1", async ({ page }) => {
  // Next.js blocks its development scripts for hosts it does not know, and React then never starts.
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("http://127.0.0.1:3100/design");
  const light = await background(page);

  await page.getByRole("radio", { name: "Dark" }).check();
  await expect.poll(() => background(page)).not.toBe(light);
});
