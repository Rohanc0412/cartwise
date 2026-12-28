import { expect, test } from "vitest";

import { initials } from "@/lib/initials";

test.each([
  ["Maya Torres", "MT"],
  ["Maya de la Torre", "MT"],
  ["  owen   clarke ", "OC"],
  ["Hana", "H"],
  ["𝒜da Lee", "𝒜L"],
  ["", ""],
])("the initials of %j are %j", (name, expected) => {
  expect(initials(name)).toBe(expected);
});
