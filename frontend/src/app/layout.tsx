import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "BriefReady | Evidence-Audited Client Scoping",
  description:
    "BriefReady helps freelancers discover what they are about to promise before they promise it.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  colorScheme: "light dark",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased flex flex-col">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:p-3 focus:underline"
        >
          Skip to main content
        </a>
        {children}
      </body>
    </html>
  );
}
