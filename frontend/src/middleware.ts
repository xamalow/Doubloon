// Each app server only serves its own screens (NEXT_PUBLIC_APP); "all" serves everything (development).
import { NextResponse, type NextRequest } from "next/server";

const APP = process.env.NEXT_PUBLIC_APP || "all";

const HOME: Record<string, string> = { bank: "/bank", business: "/business", live: "/live" };
const ALLOWED: Record<string, (p: string) => boolean> = {
  bank: (p) => p === "/" || p.startsWith("/bank"),
  business: (p) => p === "/" || p.startsWith("/business"),
  seller: (p) => p === "/" || p.startsWith("/onboarding") || p.startsWith("/dashboard"),
  live: (p) => p === "/" || p.startsWith("/live"),
};

export function middleware(req: NextRequest) {
  if (APP === "all" || !ALLOWED[APP]) return NextResponse.next();
  const path = req.nextUrl.pathname;
  if (!ALLOWED[APP](path)) return NextResponse.redirect(new URL("/", req.url));
  if (path === "/" && HOME[APP]) return NextResponse.rewrite(new URL(HOME[APP], req.url));
  return NextResponse.next();
}

// Pages only: API routes (the mock relay), the gateway proxy (/gw, public mode), Next assets and icons pass through.
export const config = { matcher: ["/((?!api|gw|_next|icon.svg|favicon.ico|brand).*)"] };
