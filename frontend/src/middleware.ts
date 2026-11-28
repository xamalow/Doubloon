// Each app server only serves its own screens (NEXT_PUBLIC_APP); "all" serves everything (development).
import { NextResponse, type NextRequest } from "next/server";

const APP = process.env.NEXT_PUBLIC_APP || "all";

const HOME: Record<string, string> = { bank: "/bank", live: "/live" };
const ALLOWED: Record<string, (p: string) => boolean> = {
  bank: (p) => p === "/" || p.startsWith("/bank"),
  seller: (p) => p === "/" || p.startsWith("/onboarding") || p.startsWith("/dashboard"),
  live: (p) => p === "/" || p.startsWith("/live"),
};

// Rewrites and redirects reuse req.nextUrl (same origin as the request) instead of building a URL from req.url:
// behind the Cloudflare tunnel req.url is https://localhost:<port>, so new URL(path, req.url) turned the home rewrite
// into a proxy call to https://localhost and failed (500), and a redirect would have sent visitors to localhost.
function to(req: NextRequest, pathname: string) {
  const url = req.nextUrl.clone();
  url.pathname = pathname;
  url.search = "";
  return url;
}

export function middleware(req: NextRequest) {
  if (APP === "all" || !ALLOWED[APP]) return NextResponse.next();
  const path = req.nextUrl.pathname;
  if (!ALLOWED[APP](path)) return NextResponse.redirect(to(req, "/"));
  if (path === "/" && HOME[APP]) return NextResponse.rewrite(to(req, HOME[APP]));
  return NextResponse.next();
}

// Pages only: API routes (the mock relay), the gateway proxy (/gw, public mode), Next assets and icons pass through.
export const config = { matcher: ["/((?!api|gw|_next|icon.svg|favicon.ico|brand).*)"] };
