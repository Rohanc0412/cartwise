import type { ComponentProps } from "react";

import type { ProductCard } from "@/components/product-card";
import type { components } from "@/lib/api/commerce-api";

type Card = Pick<ComponentProps<typeof ProductCard>, "product" | "compareAt" | "data-show">;

const tape = {
  id: "tape",
  title: "Packing Tape, 2 in x 60 yd",
  price: "24.99",
  brand: { id: 1, name: "Northfield" },
  image_url: "/design/tape.svg",
  average_rating: 4.7,
  rating_count: 53613,
};

/**
 * Invented products, one for each state of the card. The pictures are drawings in public/design,
 * so the page works without the internet and its screenshots never change by themselves.
 */
export const PRODUCTS: (Card & { state: string })[] = [
  { state: "default, square photo", product: tape },
  {
    state: "sale, 4:3 photo, long title",
    product: {
      ...tape,
      id: "toolbox",
      title:
        "Steel Toolbox with Removable Tray and Two Locking Latches, Rust Resistant, for Workshop, Garage and Job Site",
      price: "17.24",
      image_url: "/design/toolbox.svg",
      average_rating: 4.6,
      rating_count: 42161,
    },
    compareAt: "22.99",
  },
  {
    state: "hover, tall photo",
    product: {
      ...tape,
      id: "bottle",
      title: "Machine Oil, 32 oz Bottle",
      price: "108.16",
      image_url: "/design/bottle.svg",
      average_rating: 4.8,
      rating_count: 39760,
    },
    "data-show": "hover",
  },
  {
    state: "focus, wide photo",
    product: {
      ...tape,
      id: "level",
      title: "Spirit Level, 24 in, with Shockproof End Caps",
      price: "10.59",
      image_url: "/design/level.svg",
      average_rating: 4.5,
      rating_count: 32306,
    },
    "data-show": "focus",
  },
  {
    state: "3:4 photo",
    product: {
      ...tape,
      id: "cone",
      title: "Safety Cone, 18 in",
      price: "8.75",
      image_url: "/design/cone.svg",
      average_rating: 3.9,
      rating_count: 212,
    },
  },
  {
    state: "broken photo",
    product: {
      ...tape,
      id: "goggles",
      title: "Safety Goggles",
      price: "12.40",
      // This file does not exist.
      image_url: "/design/missing.svg",
      average_rating: 4.2,
      rating_count: 1874,
    },
  },
  {
    state: "no photo, no ratings, no brand",
    product: {
      ...tape,
      id: "wool",
      title: "Steel Wool",
      price: "4.98",
      image_url: null,
      brand: null,
      average_rating: 0,
      rating_count: 0,
    },
  },
];

/** Invented reviews: one short, one long enough to start folded. */
export const REVIEWS: components["schemas"]["Review"][] = [
  {
    id: 1,
    rating: 5,
    title: "Holds up well",
    text: "Two months in the workshop and it still closes like new.",
    timestamp: "2023-03-14T09:30:00Z",
    helpful_votes: 12,
    verified_purchase: true,
  },
  {
    id: 2,
    rating: 3,
    title: "Good box, weak tray",
    text: "The steel is thick and the latches close firmly. The tray bends when it is full of sockets. ".repeat(8),
    timestamp: "2022-11-02T16:05:00Z",
    helpful_votes: 1,
    verified_purchase: false,
  },
];
