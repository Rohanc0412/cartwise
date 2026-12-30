// Checks of the checkout form, and the test cards. Card numbers never leave this file's callers.

import type { components } from "@/lib/api/commerce-api";

export type ShippingAddress = components["schemas"]["ShippingAddress"];

export type Details = {
  name: string;
  email: string;
  line1: string;
  line2: string;
  city: string;
  region: string;
  postal_code: string;
};
export type Card = { number: string; expiry: string; cvc: string };
export type Errors<T> = Partial<Record<keyof T, string>>;

export const NO_DETAILS: Details = {
  name: "",
  email: "",
  line1: "",
  line2: "",
  city: "",
  region: "",
  postal_code: "",
};
export const NO_CARD: Card = { number: "", expiry: "", cvc: "" };

/** The limit of the API for one line of an address. */
export const MAX_LINE = 200;

const STATES: Record<string, string> = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado",
  CT: "Connecticut", DE: "Delaware", DC: "District of Columbia", FL: "Florida", GA: "Georgia",
  HI: "Hawaii", ID: "Idaho", IL: "Illinois", IN: "Indiana", IA: "Iowa", KS: "Kansas",
  KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland", MA: "Massachusetts",
  MI: "Michigan", MN: "Minnesota", MS: "Mississippi", MO: "Missouri", MT: "Montana",
  NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey", NM: "New Mexico",
  NY: "New York", NC: "North Carolina", ND: "North Dakota", OH: "Ohio", OK: "Oklahoma",
  OR: "Oregon", PA: "Pennsylvania", PR: "Puerto Rico", RI: "Rhode Island", SC: "South Carolina",
  SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia",
  WA: "Washington", WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming",
};

/** The code of a state, from its code or its name; null when there is no such state. */
function stateCode(text: string): string | null {
  const wanted = text.toUpperCase();
  if (Object.hasOwn(STATES, wanted)) return wanted;
  return Object.keys(STATES).find((code) => STATES[code].toUpperCase() === wanted) ?? null;
}

/** The API refuses control characters, which pasted text can contain. */
const tidy = (text: string) => text.replace(/[\s\u0000-\u001f\u007f]+/g, " ").trim();

export function cleanDetails(details: Details): Details {
  const clean = Object.fromEntries(
    Object.entries(details).map(([field, text]) => [field, tidy(text)]),
  ) as Details;
  return { ...clean, region: stateCode(clean.region) ?? clean.region };
}

export function checkDetails(details: Details): Errors<Details> {
  const { name, email, line1, city, region, postal_code: zip } = cleanDetails(details);
  const errors: Errors<Details> = {};
  if (!name) errors.name = "Enter the name of the person who gets the package.";
  if (!email) errors.email = "Enter your email address.";
  else if (!/^[^\s@]+@[^\s@]+\.[^\s@.]{2,}$/.test(email)) {
    errors.email = "Enter a full email address, like name@example.com.";
  }
  if (!line1) errors.line1 = "Enter the street and house number.";
  if (!city) errors.city = "Enter the city.";
  if (!region) errors.region = "Enter the state.";
  else if (!stateCode(region)) errors.region = "Enter a US state, like IL or Illinois.";
  if (!zip) errors.postal_code = "Enter the ZIP code.";
  else if (!/^\d{5}(-\d{4})?$/.test(zip)) {
    errors.postal_code = "Enter a ZIP code with 5 digits, like 62701.";
  }
  return errors;
}

export function toAddress(details: Details): ShippingAddress {
  const { name, line1, line2, city, region, postal_code } = cleanDetails(details);
  return { name, line1, line2: line2 || null, city, region, postal_code, country: "US" };
}

/**
 * The numbers that Stripe publishes for tests, each with the PaymentMethod that stands for it. The
 * token is all that the API gets. A real card is refused, so nobody can type one in by mistake.
 */
const TEST_CARDS: Record<string, { brand: string; token: string }> = {
  "4242424242424242": { brand: "Visa", token: "pm_card_visa" },
  "5555555555554444": { brand: "Mastercard", token: "pm_card_mastercard" },
  "378282246310005": { brand: "American Express", token: "pm_card_amex" },
  // Declined by Stripe; the simulated provider accepts every token.
  "4000000000000002": { brand: "Visa", token: "pm_card_visa_chargeDeclined" },
};
export const TEST_CARD: Card = { number: "4242 4242 4242 4242", expiry: "12 / 34", cvc: "123" };

const digits = (text: string) => text.replace(/\D/g, "");

export const formatCardNumber = (text: string) =>
  digits(text).slice(0, 19).replace(/(\d{4})(?=\d)/g, "$1 ");

export function formatExpiry(text: string): string {
  const typed = digits(text).slice(0, 4);
  return typed.length > 2 ? `${typed.slice(0, 2)} / ${typed.slice(2)}` : typed;
}

export function checkCard(card: Card, now: Date): Errors<Card> {
  const errors: Errors<Card> = {};
  const number = digits(card.number);
  if (!number) errors.number = "Enter a card number.";
  else if (!Object.hasOwn(TEST_CARDS, number)) {
    errors.number = `Only test cards work in this store. Use ${TEST_CARD.number}.`;
  }

  const expiry = digits(card.expiry);
  const month = Number(expiry.slice(0, 2));
  if (expiry.length !== 4 || month < 1 || month > 12) {
    errors.expiry = "Enter the month and year, like 12 / 34.";
  } else if (new Date(2000 + Number(expiry.slice(2)), month) <= now) {
    // A card is valid until the end of its month.
    errors.expiry = "This date has passed. Enter a later one.";
  }

  const cvcLength = /^3[47]/.test(number) ? 4 : 3;
  if (digits(card.cvc).length !== cvcLength || /\D/.test(card.cvc.trim())) {
    errors.cvc = `Enter the ${cvcLength} digits of the security code.`;
  }
  return errors;
}

/** What the API and the summary need of a card that has no errors. */
export function describeCard(card: Card): { token: string; label: string } {
  const number = digits(card.number);
  const { brand, token } = TEST_CARDS[number];
  return { token, label: `${brand} ending in ${number.slice(-4)}` };
}
