import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Nav } from "@/components/Nav";
import { RealVsSimulated } from "@/components/RealVsSimulated";
import { BankFooter, BankHeader, LiveHeader, SellerHeader } from "@/components/shells";
import { APP } from "@/lib/config";
import { Providers } from "./providers";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

const META: Record<string, Metadata> = {
  bank: { title: "Partner Bank (simulated)", description: "Your accounts and your AI agent's wallet." },
  seller: { title: "Doubloon, sell your data to AI agents", description: "Turn your proprietary content into data AI agents can discover, negotiate and pay for." },
  live: { title: "Doubloon network, live", description: "AI agents, sellers and the bank, as it happens." },
  all: {
    title: "Doubloon, a bank-run network where AI agents buy information",
    description: "AI assistants buy exactly the piece of information they need from verified sellers, through an agent wallet at their bank.",
  },
};

export const metadata: Metadata = META[APP] ?? META.all;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const bank = APP === "bank";
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} antialiased ${bank ? "theme-bank" : ""}`}>
        <Providers>
          {bank ? <BankHeader /> : APP === "seller" ? <SellerHeader /> : APP === "live" ? <LiveHeader /> : <Nav />}
          <main className={`mx-auto px-4 py-6 sm:px-6 ${bank ? "max-w-5xl" : "max-w-[1400px]"}`}>{children}</main>
          {bank ? <BankFooter /> : <RealVsSimulated />}
        </Providers>
      </body>
    </html>
  );
}
