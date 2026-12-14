import type { Metadata, Viewport } from "next";
import { headers } from "next/headers";
import { Inter, Source_Serif_4 } from "next/font/google";
import "./globals.css";
import { SwRegister } from "./sw-register";

const inter = Inter({ subsets: ["latin"], weight: ["400", "500", "600", "700"], variable: "--font-inter", display: "swap" });
const serif = Source_Serif_4({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-serif4", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Aakshara by Manima", template: "%s · Aakshara by Manima" },
  description: "Aakshara Pathashala and Aakshara Kalashala by Manima: school and college management on one secure platform.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icons/aakshara.svg", apple: "/icons/icon-192.png" },
};

export const viewport: Viewport = { themeColor: "#10234B", width: "device-width", initialScale: 1 };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // SEC-18: reading the request headers makes every page render per request so Next.js can attach the CSP nonce
  // (set in src/proxy.ts) to its scripts. Static prerendering would emit scripts the nonce CSP blocks.
  await headers();
  return (
    <html lang="en" className={`${inter.variable} ${serif.variable}`}>
      <body>
        <a className="skip" href="#main">Skip to main content</a>
        {children}
        <SwRegister />
      </body>
    </html>
  );
}
