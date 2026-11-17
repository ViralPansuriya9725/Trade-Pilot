import type { Metadata } from "next";
import "./globals.css";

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
    <html lang="en" className="dark">
      <body className="bg-background text-lightText antialiased">
        {children}
      </body>
    </html>
  );
}
