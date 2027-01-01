import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import type { ReactNode } from "react";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
});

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

const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem("briefready-theme");var r=document.documentElement;var m=document.querySelector('meta[name="color-scheme"]');if(t==="dark"){r.classList.remove("light");r.classList.add("dark");if(m)m.content="dark";}else{r.classList.remove("dark");r.classList.add("light");if(m)m.content="light";}}catch(e){}})();`;

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en" className={`light ${inter.className}`} suppressHydrationWarning>
      <head>
        <meta name="color-scheme" content="light" />
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-screen text-[15px] antialiased flex flex-col selection:bg-indigo-500/25 selection:text-indigo-900 dark:selection:text-indigo-200">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-3 focus:py-2 focus:text-xs focus:font-semibold focus:text-white"
        >
          Skip to main content
        </a>
        {children}
      </body>
    </html>
  );
}
