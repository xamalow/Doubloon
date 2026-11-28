import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Nav } from "@/components/Nav";
import { RealVsSimulated } from "@/components/RealVsSimulated";
import { BankHeader, BusinessHeader, LiveHeader, SellerHeader } from "@/components/shells";
import { APP } from "@/lib/config";
import { Providers } from "./providers";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

const META: Record<string, Metadata> = {
  bank: { title: "WeBank", description: "Your accounts and your agent wallet.", icons: { icon: "/brand/webank-crest.svg" } },
  business: { title: "WeBank Business", description: "Your company's accounts and incoming payments.", icons: { icon: "/brand/webank-crest.svg" } },
  seller: { title: "Doubloon by WeBank", description: "Sell your data to AI agents, through your bank.", icons: { icon: "/brand/webank-crest.svg" } },
  live: { title: "Doubloon network, live", description: "AI agents, sellers and the bank, as it happens." },
  all: {
    title: "Doubloon, a bank-run network where AI agents buy information",
    description: "AI assistants buy exactly the piece of information they need from verified sellers, through an agent wallet at their bank.",
  },
};

// Tab icon: the bank's for the two bank apps, Doubloon's for the others.
export const metadata: Metadata = { icons: { icon: "/brand/doubloon-icon.svg" }, ...(META[APP] ?? META.all) };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  // Doubloon sells under the bank's crest: the seller app wears the bank's colours too.
  const bank = APP === "bank" || APP === "business" || APP === "seller";
  const header = APP === "bank" ? <BankHeader /> : APP === "business" ? <BusinessHeader /> : APP === "seller" ? <SellerHeader /> : APP === "live" ? <LiveHeader /> : <Nav />;
  return (
    // A slightly larger base size: every rem-based size scales with it.
    <html lang="en" className="text-[17px]">
      <body className={`${geistSans.variable} ${geistMono.variable} antialiased ${bank ? "theme-bank" : APP === "live" ? "theme-live" : ""}`}>
        <Providers>
          {header}
          <main className={`mx-auto px-4 sm:px-6 ${APP === "live" ? "max-w-[1500px] py-5" : APP === "all" ? "max-w-[1400px] py-8" : "max-w-6xl py-8"}`}>{children}</main>
          {APP === "all" ? <RealVsSimulated /> : <p className="pt-10 pb-6 text-center text-[11px] text-muted/70">Built for hackathon purposes</p>}
        </Providers>
      </body>
    </html>
  );
}
