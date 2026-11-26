import type { Metadata } from "next";
import "./globals.css";
import { THEME_BOOT } from "@/lib/theme";

export const metadata: Metadata = {
  title: "TradePilot – Automated Indian Stock Market Intelligence",
  description: "Institutional-grade automated trading intelligence and paper trading platform for NSE & BSE.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT }} />
      </head>
      <body className="bg-background text-lightText antialiased">
        {children}
      </body>
    </html>
  );
}
