import type { Metadata } from "next";
import localFont from "next/font/local";

import { Toaster } from "@/components/ui/toast";
import { themeScript } from "@/lib/theme";
import "./globals.css";

// The files are in the repo, so pages look the same without internet. They hold only Latin letters.
const geist = localFont({
  src: "./fonts/geist-latin.woff2",
  weight: "100 900",
  variable: "--font-geist",
});
const hepta = localFont({
  src: "./fonts/hepta-slab-latin.woff2",
  weight: "1 900",
  variable: "--font-hepta",
  adjustFontFallback: "Times New Roman",
});

export const metadata: Metadata = {
  title: { default: "Cartwise", template: "%s – Cartwise" },
  description: "Online store with search and recommendations",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The theme script changes <html> before React starts.
    <html
      lang="en"
      className={`${geist.variable} ${hepta.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="flex min-h-full flex-col">
        {children}
        <Toaster />
      </body>
    </html>
  );
}
