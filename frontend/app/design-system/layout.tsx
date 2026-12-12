import type { Metadata } from "next";

export const metadata: Metadata = { title: "Design system · Content Garden" };

// The shell steps aside for this route, so the sandbox is a plain page on the new tokens.
export default function Layout({ children }: { children: React.ReactNode }) {
  return <div data-ds-sandbox className="min-h-dvh bg-bg text-body text-ink antialiased">{children}</div>;
}
