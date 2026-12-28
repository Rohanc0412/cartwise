import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

// Needs commerce-api with Redis and a catalog with reviews. The shoppers come from the catalog.

test.beforeEach(async ({ page }) => {
  // No photo host is reached, as in browse.spec.ts.
  await page.route(
    (url) =>
      !["localhost", "127.0.0.1"].includes(url.hostname) ||
      (url.pathname === "/_next/image" && /^https?:/.test(url.searchParams.get("url") ?? "")),
    (route) => route.abort(),
  );
});

const signInButton = (page: Page) => page.getByRole("button", { name: "Sign in", exact: true });
const dialog = (page: Page) => page.getByRole("dialog", { name: "Sign in as a sample shopper" });
const rows = (page: Page) => dialog(page).getByRole("listitem").getByRole("button");
const account = (page: Page) => page.getByRole("button", { name: /^Account of / });
const menu = (page: Page) => page.getByRole("dialog", { name: "Account" });

async function sessionCookie(page: Page) {
  const cookies = await page.context().cookies();
  return cookies.find(({ name }) => name === "cartwise_session");
}

test("a visitor signs in, switches and signs out with only the keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(signInButton(page)).toBeVisible();
  const guest = await sessionCookie(page);
  expect(guest).toMatchObject({ httpOnly: true, sameSite: "Lax" });

  await signInButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(rows(page)).toHaveCount(6);
  await rows(page).first().focus();
  await page.keyboard.press("Enter");

  await expect(dialog(page)).toBeHidden();
  await expect(account(page)).toBeFocused();
  const first = await account(page).getAttribute("aria-label");
  expect((await sessionCookie(page))?.value).not.toBe(guest?.value);

  // The session outlives the page.
  await page.reload();
  await expect(account(page)).toHaveAccessibleName(first!);

  await account(page).press("Enter");
  await menu(page).getByRole("button", { name: "Switch shopper" }).press("Enter");
  await expect(rows(page).first()).toHaveAttribute("aria-current", "true");
  await rows(page).nth(1).press("Enter");
  await expect(dialog(page)).toBeHidden();
  await expect(account(page)).toBeFocused();
  await expect(account(page)).not.toHaveAccessibleName(first!);

  await account(page).press("Enter");
  await menu(page).getByRole("button", { name: "Sign out" }).press("Enter");
  await expect(signInButton(page)).toBeFocused();
  await page.reload();
  await expect(signInButton(page)).toBeVisible();
});

test("a failed list of shoppers can be loaded again", async ({ page }) => {
  await page.route("**/auth/sample-shoppers", (route) => route.abort());
  await page.goto("/");
  await signInButton(page).click();
  await expect(dialog(page).getByText("Shoppers didn't load")).toBeVisible();

  await page.unroute("**/auth/sample-shoppers");
  await dialog(page).getByRole("button", { name: "Try again" }).click();
  await expect(rows(page)).toHaveCount(6);
});

test("a failed sign-in says so and can be tried again", async ({ page }) => {
  await page.route("**/auth/sign-in", (route) => route.abort());
  await page.goto("/");
  await signInButton(page).click();
  await rows(page).first().click();
  await expect(dialog(page).getByRole("alert")).toContainText("The sign-in didn't work");

  await page.unroute("**/auth/sign-in");
  await rows(page).first().click();
  await expect(account(page)).toBeVisible();
});

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    // Without motion, axe never measures the contrast of a half faded-in element.
    test.use({ colorScheme: theme, contextOptions: { reducedMotion: "reduce" } });

    test("axe finds nothing in the dialog and the menu, which fit on a phone", async ({ page }) => {
      const check = async () => {
        const { violations } = await new AxeBuilder({ page }).include("[role=dialog]").analyze();
        expect(violations.map(({ id, nodes }) => ({ id, html: nodes[0].html }))).toEqual([]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
      };
      await page.setViewportSize({ width: 375, height: 800 });
      await page.goto("/");
      await signInButton(page).click();
      await expect(rows(page)).toHaveCount(6);
      await check();

      await rows(page).first().click();
      await account(page).click();
      await expect(menu(page)).toBeVisible();
      await check();
    });
  });
}
