// Each app server only serves its own screens (NEXT_PUBLIC_APP); "all" serves everything (development).
import { NextResponse, type NextRequest } from "next/server";

const APP = process.env.NEXT_PUBLIC_APP || "all";

const ALLOWED: Record<string, (p: string) => boolean> = {
  bank: (p) => p === "/" || p.startsWith("/bank"),
  seller: (p) => p === "/" || p.startsWith("/onboarding") || p.startsWith("/dashboard"),
  live: (p) => p === "/" || p.startsWith("/live") || p === "/demo",
};

// Behind the Cloudflare tunnel Next sees requests as https://localhost:<port> while it listens on http, so any
// absolute URL built here (rewrite or redirect) became a call or a redirect to https://localhost. The home page
// rewrite (/ -> /bank, /live) is therefore done in next.config.ts (always internal), and redirects go to the
// public host of the request.
// The public origin of the request (the host the visitor typed), never the local server address.
function home(req: NextRequest) {
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? req.nextUrl.host;
  const proto = (req.headers.get("x-forwarded-proto") ?? req.nextUrl.protocol.replace(":", "")).split(",")[0];
  return `${proto}://${host}/`;
}

export function middleware(req: NextRequest) {
  if (APP === "all" || !ALLOWED[APP]) return NextResponse.next();
  if (!ALLOWED[APP](req.nextUrl.pathname)) return NextResponse.redirect(home(req));
  return NextResponse.next();
}

// Pages only: API routes (the mock relay), the gateway proxy (/gw, public mode), Next assets and icons pass through.
export const config = { matcher: ["/((?!api|gw|_next|icon.svg|favicon.ico|brand).*)"] };
