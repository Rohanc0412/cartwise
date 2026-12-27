import { describe, expect, test } from "vitest";

import { matchWords, suggestSpelling } from "./search-text";

const matches = (text: string, query: string) =>
  matchWords(text, query)
    .filter(({ match }) => match)
    .map(({ text: part }) => part);

describe("the words of a query in a title", () => {
  test.each([
    ["SONY Headphone cable", "headphones", ["Headphone"]],
    ["Drill Bits, 1/2 in. Drill", "drill bit", ["Drill", "Bits", "Drill"]],
    ["Batteries and Boxes", "battery box", ["Batteries", "Boxes"]],
    ["Pennsylvania Flag", "pen", []],
    ["Glass Beaker", "glas", []],
    ["Tape for the Lab", "for the tape", ["Tape"]],
    ["Stainless Steel Bolt", "bolt -steel", ["Bolt"]],
    ["Stainless Steel Bolt", 'bolt -"stainless steel"', ["Bolt"]],
    ["M8-1.25 Hex Nut", "m8", ["M8"]],
    ["C++ (Guide)", "c++ (guide)", ["C", "Guide"]],
  ])("%s, searched with %s", (text, query, expected) => {
    expect(matches(text, query)).toEqual(expected);
  });

  test("the parts together are the title", () => {
    const title = "  Drill – 6\" Bits (drill)!";
    expect(
      matchWords(title, "drill")
        .map(({ text }) => text)
        .join(""),
    ).toBe(title);
  });
});

describe("a spelling suggestion", () => {
  const labels = ["Maxi Pro with Headphones", "2-in-1 Screwdriver", "Led Holder Flat Headfor Lamps"];

  test.each([
    ["headfones", "headphones"],
    ["scewdriver set", "screwdriver set"],
    ["headphone", null],
    ["Screwdrivers", null],
    ["zzzzzz", null],
    ["lad", null],
  ])("for %s is %s", (query, expected) => {
    expect(suggestSpelling(query, labels)).toBe(expected);
  });
});
