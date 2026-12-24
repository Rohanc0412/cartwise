import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";

import { RatingStars } from "@/components/rating-stars";

function render(value: number, count = 10) {
  const html = renderToStaticMarkup(<RatingStars value={value} count={count} />);
  return {
    label: html.match(/aria-label="([^"]*)"/)?.[1],
    stars: [...html.matchAll(/data-star="(\w+)"/g)].map((match) => match[1]).join(" "),
    html,
  };
}

test.each([
  [4.7, 201742, "Rated 4.7 out of 5 from 201,742 ratings"],
  [4, 2, "Rated 4 out of 5 from 2 ratings"],
  [3.5, 1, "Rated 3.5 out of 5 from 1 rating"],
])("a rating of %s from %s is announced as '%s'", (value, count, label) => {
  expect(render(value, count).label).toBe(label);
});

test.each([
  [5, "full full full full full"],
  [4.8, "full full full full full"],
  [4.7, "full full full full half"],
  [3.5, "full full full half empty"],
  [3.2, "full full full empty empty"],
  [0.5, "half empty empty empty empty"],
])("a rating of %s draws the nearest half star", (value, stars) => {
  expect(render(value).stars).toBe(stars);
});

test("a product without ratings says so instead of showing zero stars", () => {
  const { html, stars } = render(0, 0);

  expect(html).toContain("No ratings yet");
  expect(stars).toBe("");
});

test("the stars of one review have no count", () => {
  const html = renderToStaticMarkup(<RatingStars value={4} />);

  expect(html).toContain('aria-label="Rated 4 out of 5"');
  expect(html.replace(/<[^>]+>/g, "")).toBe("");
});
