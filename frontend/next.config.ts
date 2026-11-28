import type { NextConfig } from "next";

// Security headers on every page. No strict script CSP: wagmi and the MetaMask provider need inline
// scripts in dev; framing is refused instead (clickjacking on the wallet and approval buttons).
const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  // One build folder per app (bank, seller, live), so three servers can run side by side.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // Public mode (scripts/demo-apps.mjs --public): the apps are reached on https://<app>.doubloonhq.com through the
  // Cloudflare tunnel, behind Cloudflare Access.
  allowedDevOrigins: ["*.doubloonhq.com"],
  // The browser calls the gateway on the app's own origin (/gw/...): the app server forwards to the local gateway,
  // so the gateway is never published on the internet.
  async rewrites() {
    const gateway = (process.env.GATEWAY_INTERNAL_URL || "http://localhost:8000").replace(/\/$/, "");
    // Each app's home page (/ -> its first screen). Done here, not in the middleware: a config rewrite to a path is
    // always internal, also behind the tunnel.
    const home = ({ bank: "/bank", live: "/live" } as Record<string, string>)[process.env.NEXT_PUBLIC_APP || ""];
    return {
      beforeFiles: home ? [{ source: "/", destination: home }] : [],
      afterFiles: [{ source: "/gw/:path*", destination: `${gateway}/:path*` }],
      fallback: [],
    };
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
