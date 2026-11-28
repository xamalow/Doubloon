import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Nav } from "@/components/Nav";
import { RealVsSimulated } from "@/components/RealVsSimulated";
import { Providers } from "./providers";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Doubloon, a bank-run network where AI agents buy information",
  description:
    "AI assistants buy exactly the piece of information they need from verified sellers, through an agent wallet at their bank: mandate, compliance and on-chain settlement before delivery.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} antialiased`}>
        <Providers>
          <Nav />
          <main className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6">{children}</main>
          <RealVsSimulated />
        </Providers>
      </body>
    </html>
  );
}
