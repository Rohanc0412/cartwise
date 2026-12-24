import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";

import Loading from "./loading";

test("the headline and both sections are there before the data", () => {
  const html = renderToStaticMarkup(<Loading />);

  expect(html).toMatch(/<h1[^>]*>Supplies for/);
  expect(html).toMatch(/<h2[^>]*>Shop by category<\/h2>/);
  expect(html).toMatch(/<h2[^>]*>Top rated<\/h2>/);
});
