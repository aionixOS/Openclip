import type { Metadata } from "next";
import "./globals.css";
import { Suspense } from "react";
import { Navbar } from "@/components/layout/Navbar";
import { FeedbackProvider } from "@/components/ui/Feedback";

export const metadata: Metadata = {
  title: "Content Garden — Grow petals from your flowers",
  description: "A local-first garden for your videos. Cut petals from each flower, add captions, and tend them until they bloom on Reels and Shorts.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body>
        <FeedbackProvider>
        <div className="relative flex min-h-screen flex-col bg-black">
          {/* Navbar reads useSearchParams; without a Suspense boundary every page fails to prerender */}
          <Suspense fallback={<div className="h-[73px]" />}>
            <Navbar />
          </Suspense>
          <main className="flex-1">
            {children}
          </main>
        </div>
        </FeedbackProvider>
      </body>
    </html>
  );
}
