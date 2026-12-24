import { expect, test } from "@playwright/test";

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
const name = route.slice(1).replace(/[^\w-]+/g, "-") || "home";

for (const width of WIDTHS) {
  for (const theme of THEMES) {
    test(`${route} at ${width} px, ${theme}`, async ({ browser }) => {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        colorScheme: theme,
        reducedMotion: "reduce",
      });
      const response = await page.goto(route, { waitUntil: "networkidle" });
      expect(response?.ok(), `${route} answered ${response?.status()}`).toBe(true);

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
      await page.screenshot({
        path: `test-results/shots/${name}-${width}-${theme}.png`,
        fullPage: true,
        // The button of the Next.js dev tools
        style: "nextjs-portal { display: none }",
      });
      await page.close();
    });
  }
}
