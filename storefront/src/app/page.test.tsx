import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";

import Home from "@/app/page";

test("home page shows the store name as its heading", () => {
  expect(renderToStaticMarkup(<Home />)).toMatch(/<h1[^>]*>Cartwise<\/h1>/);
});
