import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";

import { Price } from "@/components/price";

function textOf(element: React.ReactElement) {
  return renderToStaticMarkup(element).replace(/<[^>]+>/g, "");
}

test.each([
  ["19.99", "$19.99"],
  ["5", "$5.00"],
  ["0.50", "$0.50"],
  ["1234.5", "$1,234.50"],
  ["1000000.00", "$1,000,000.00"],
])("formats %s as %s in every size", (amount, expected) => {
  expect(textOf(<Price amount={amount} size="sm" />)).toBe(expected);
  expect(textOf(<Price amount={amount} />)).toBe(expected);
  expect(textOf(<Price amount={amount} size="lg" />)).toBe(expected);
});

test("a sale shows both prices, named for screen readers, and strikes the old one", () => {
  const sale = <Price amount="14.99" compareAt="19.99" />;

  expect(textOf(sale)).toBe("Sale price $14.99Regular price $19.99");
  expect(renderToStaticMarkup(sale)).toMatch(/<s\b.*\$19\.99<\/s>/);
});

test.each(["19.99", "9.99", null, undefined])(
  "a price of 19.99 is no sale when the price before was %s",
  (compareAt) => {
    const html = renderToStaticMarkup(<Price amount="19.99" compareAt={compareAt} />);

    expect(html).not.toContain("Sale price");
    expect(html).not.toContain("<s ");
  },
);

test("prices are compared as numbers, not as text", () => {
  expect(textOf(<Price amount="99.00" compareAt="100.00" />)).toContain("Sale price $99.00");
});
