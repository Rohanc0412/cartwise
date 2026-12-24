import { type NextRequest, NextResponse } from "next/server";

/**
 * Only whole pages: links and their prefetches send "rsc". They need no status, and in production
 * a prefetch that waits for the metadata never ends.
 */
export const config = {
  matcher: [
    { source: "/c/:category", missing: [{ type: "header", key: "rsc" }] },
    { source: "/p/:id", missing: [{ type: "header", key: "rsc" }] },
  ],
};

/**
 * Makes Next.js wait for generateMetadata before it answers, so a 404 or 308 from there becomes the
 * status of the response. Next.js decides this by the user agent: see htmlLimitedBots in
 * next.config.ts. A new page that sets its status in generateMetadata belongs in the matcher.
 */
export function proxy(request: NextRequest) {
  const headers = new Headers(request.headers);
  headers.set("user-agent", `${headers.get("user-agent") ?? ""} wait-for-metadata`.trim());
  return NextResponse.next({ request: { headers } });
}
