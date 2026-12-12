import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import "./ds.css";
import { Suspense } from "react";
import { themeInitScript } from "@/components/ds/theme";
import { ToastProvider } from "@/components/ds/feedback";
import { AppShell } from "@/components/shell/AppShell";
import { FeedbackProvider } from "@/components/ui/Feedback";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "Content Garden",
  description: "Create, approve, schedule and learn across every channel. Nothing publishes without your approval.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark" className={`dark ${inter.variable}`} suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: themeInitScript }} /></head>
      <body className="bg-bg font-ui text-ink">
        <ToastProvider>
          <FeedbackProvider>
            {/* the shell reads usePathname and its popovers read the URL; Suspense keeps every page prerenderable */}
            <Suspense fallback={null}><AppShell>{children}</AppShell></Suspense>
          </FeedbackProvider>
        </ToastProvider>
      </body>
    </html>
  );
}
