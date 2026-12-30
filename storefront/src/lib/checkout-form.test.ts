import { expect, test } from "vitest";

import {
  type Card,
  checkCard,
  checkDetails,
  cleanDetails,
  describeCard,
  formatCardNumber,
  formatExpiry,
  NO_CARD,
  NO_DETAILS,
  TEST_CARD,
  toAddress,
} from "@/lib/checkout-form";

const details = {
  name: " Maya\tTorres ",
  email: "maya@example.com",
  line1: "1 Main Street",
  line2: "",
  city: "Springfield",
  region: "illinois",
  postal_code: "62701",
};
const now = new Date(2026, 11, 30);

test("a full address passes, and is tidied for the API", () => {
  expect(checkDetails(details)).toEqual({});
  expect(toAddress(details)).toEqual({
    name: "Maya Torres",
    line1: "1 Main Street",
    line2: null,
    city: "Springfield",
    region: "IL",
    postal_code: "62701",
    country: "US",
  });
  expect(cleanDetails(details).region).toBe("IL");
});

test("every empty field but the second address line has an error", () => {
  expect(Object.keys(checkDetails(NO_DETAILS))).toEqual([
    "name",
    "email",
    "line1",
    "city",
    "region",
    "postal_code",
  ]);
  expect(checkDetails({ ...details, name: "  " }).name).toBeDefined();
});

test.each(["maya", "maya@", "maya@example", "maya@example.", "ma ya@example.com", "a@b@c.com"])(
  "%s is no email address",
  (email) => expect(checkDetails({ ...details, email }).email).toMatch(/name@example.com/),
);

test("states need a real code or name, and ZIP codes 5 or 9 digits", () => {
  expect(checkDetails({ ...details, region: "XX" }).region).toBeDefined();
  expect(checkDetails({ ...details, region: "constructor" }).region).toBeDefined();
  expect(checkDetails({ ...details, postal_code: "6270" }).postal_code).toBeDefined();
  expect(checkDetails({ ...details, postal_code: "62701-1234" }).postal_code).toBeUndefined();
});

test("the test card passes, and only its token and last digits go on", () => {
  expect(checkCard(TEST_CARD, now)).toEqual({});
  expect(describeCard(TEST_CARD)).toEqual({ token: "pm_card_visa", label: "Visa ending in 4242" });
});

test("a card that could be real is refused", () => {
  const card = { ...TEST_CARD, number: "4111 1111 1111 1111" };
  expect(checkCard(card, now).number).toMatch(/Only test cards/);
});

test.each<[string, Partial<Card>, keyof Card]>([
  ["no number", { number: "" }, "number"],
  ["month 13", { expiry: "13 / 34" }, "expiry"],
  ["half a date", { expiry: "12" }, "expiry"],
  ["last month", { expiry: "11 / 26" }, "expiry"],
  ["a short code", { cvc: "12" }, "cvc"],
  ["letters in the code", { cvc: "123a" }, "cvc"],
  ["3 digits for American Express", { number: "378282246310005" }, "cvc"],
])("%s is an error", (_name, change, field) => {
  expect(Object.keys(checkCard({ ...TEST_CARD, ...change }, now))).toEqual([field]);
});

test("a card is valid until the end of its month", () => {
  expect(checkCard({ ...TEST_CARD, expiry: "12 / 26" }, now)).toEqual({});
  expect(Object.keys(checkCard(NO_CARD, now))).toEqual(["number", "expiry", "cvc"]);
});

test("numbers get their spaces while they are typed", () => {
  expect(formatCardNumber("42424")).toBe("4242 4");
  expect(formatCardNumber("4242")).toBe("4242");
  expect(formatExpiry("12")).toBe("12");
  expect(formatExpiry("123")).toBe("12 / 3");
  expect(formatExpiry("12 / 345")).toBe("12 / 34");
});
