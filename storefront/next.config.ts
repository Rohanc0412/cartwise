import { existsSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";

import type { NextConfig } from "next";

// The .env of the repository also holds secrets, so take only these two variables from it.
// Variables that are already set win.
const envFile = "../.env";
const shared = existsSync(envFile) ? parseEnv(readFileSync(envFile, "utf8")) : {};
for (const name of ["COMMERCE_API_URL", "SEARCH_API_URL"]) {
  const value = process.env[name] ?? shared[name];
  if (value !== undefined) process.env[name] = value;
}

const nextConfig: NextConfig = {
  // Both options stop `next dev` from writing its own blocks into AGENTS.md.
  agentRules: false,
  experimental: { agentUpgrade: false },
  // `next dev` trusts only localhost; without this, pages opened at 127.0.0.1 ignore every click.
  allowedDevOrigins: ["127.0.0.1"],
  // Everyone can read these values in the browser code: list each one by name, never a secret.
  env: {
    NEXT_PUBLIC_COMMERCE_API_URL: process.env.COMMERCE_API_URL,
    NEXT_PUBLIC_SEARCH_API_URL: process.env.SEARCH_API_URL,
  },
  images: {
    // The photos of the catalog
    remotePatterns: [{ protocol: "https", hostname: "m.media-amazon.com", pathname: "/images/**" }],
  },
  // The browser reaches the session endpoints through this address of the store itself. It would not
  // send their SameSite cookie from localhost:3100 to 127.0.0.1:8101, which is another site.
  rewrites: async () => [
    {
      source: "/api/commerce/:path*",
      destination: `${process.env.COMMERCE_API_URL || "http://127.0.0.1:8101"}/:path*`,
    },
  ],
  cacheComponents: true,
  // src/proxy.ts adds this to the user agent of the pages that wait for generateMetadata. It takes
  // the place of the bots listed by Next.js, which need the same only on those pages.
  htmlLimitedBots: /wait-for-metadata/,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
