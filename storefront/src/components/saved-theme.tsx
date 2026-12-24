"use client";

import { useLayoutEffect } from "react";

import { applySavedTheme } from "@/lib/theme";

/**
 * Puts the saved theme back before the first paint. On a 404 from generateMetadata React builds
 * <html> again in the browser, which drops what the theme script has set.
 */
export function SavedTheme() {
  useLayoutEffect(applySavedTheme, []);
  return null;
}
