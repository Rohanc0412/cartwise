import { expect, test } from "@playwright/test";

import { SCENES } from "./shot-scenes";

// `make ui-shots ROUTE=/design` runs this file; it is no test of the store.
const WIDTHS = [375, 768, 1280];
const THEMES = ["light", "dark"] as const;

// The slash may be missing: Git Bash turns an argument like ROUTE=/design into a Windows path.
const route = `/${(process.env.ROUTE ?? "").replace(/^\//, "")}`;
if (route === "/" && process.env.ROUTE !== "/") {
  throw new Error("Set the route, for example: make ui-shots ROUTE=/design");
}
if (/^\/[A-Z]:/i.test(route)) {
  throw new Error("Git Bash changed the route to a path; leave out the slash: ROUTE=design");
}
// A text to type into the command palette, which is then open on the screenshots.
const palette = process.env.PALETTE;
const name =
  (route.slice(1).replace(/[^\w-]+/g, "-") || "home") + (palette ? "-palette" : "");

// Some routes show nothing without a cart, so they have scenes: every state that a shopper can see.
const scenes = SCENES[route] ?? { "": {} };
const wanted = process.env.SCENE?.split(",") ?? Object.keys(scenes);
for (const scene of wanted) {
  if (!scenes[scene]) {
    throw new Error(`${route} has no scene "${scene}", only: ${Object.keys(scenes).join(", ")}`);
  }
}
const shots = wanted.flatMap((scene) =>
  WIDTHS.flatMap((width) => THEMES.map((theme) => ({ scene, width, theme }))),
);

test.describe.configure({ mode: "parallel" });
for (const { scene, width, theme } of shots) {
  test(`${route} ${scene} at ${width} px, ${theme}`, async ({ browser }) => {
    const page = await browser.newPage({
      viewport: { width, height: 900 },
      colorScheme: theme,
      reducedMotion: "reduce",
    });
    await scenes[scene].prepare?.(page);
    const response = await page.goto(route, { waitUntil: "networkidle" });
    expect(response?.ok(), `${route} answered ${response?.status()}`).toBe(true);

    await scenes[scene].act?.(page);
    const dialog = (await page.getByRole("dialog").count()) > 0;

    // A virtual list has only the rows near the screen, and is too high for one picture. So this
    // takes a high screen instead of the whole page.
    const virtual = (await page.locator("[data-virtual-list]").count()) > 0;
    if (virtual && !palette) {
      await page.setViewportSize({ width, height: 1800 });
      await page.waitForLoadState("networkidle");
    }
    if (palette) {
      await page.keyboard.press("Control+k");
      await page.getByRole("dialog").getByRole("combobox").fill(palette);
      await expect(page.getByRole("option").nth(1)).toBeVisible();
      await page.waitForLoadState("networkidle");
    }

    // Photos below the first screen load only when asked to.
    await page.evaluate(async () => {
      const images = [...document.images];
      for (const image of images) image.loading = "eager";
      // A photo that fails rejects; the next step waits for its placeholder.
      await Promise.allSettled([document.fonts.ready, ...images.map((image) => image.decode())]);
    });
    await page.waitForFunction(() =>
      [...document.images].every((image) => image.complete && image.naturalWidth > 0),
    );
    // A sticky bar would else be where the last click scrolled the page to.
    if (!dialog) await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({
      path: `test-results/shots/${name}${scene && `-${scene}`}-${width}-${theme}.png`,
      fullPage: !virtual && !palette && !dialog,
      // The button of the Next.js dev tools
      style: "nextjs-portal { display: none }",
    });
    await page.close();
  });
}
