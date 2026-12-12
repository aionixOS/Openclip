import Link from "next/link";
import { EmptyState } from "@/components/ds/feedback";
import { focusRing } from "@/components/ds/primitives";
import { cn } from "@/lib/utils";
import type { Page } from "./nav";

/** Placeholder for a screen that lands in a later phase. It links to whatever does the job today, so nothing is unreachable. */
export function Stub({ page, today }: { page: Page; today: { href: string; label: string }[] }) {
  return (
    <EmptyState icon={page.icon} title={`${page.title} arrives in phase ${page.phase}`}
      action={today.length ? <div className="flex flex-wrap justify-center gap-2">{today.map((t) => <Link key={t.href} href={t.href} className={cn("m-press inline-flex min-h-10 items-center rounded-btn border border-line2 bg-card px-4 text-body font-medium text-ink hover:bg-panel2", focusRing)}>{t.label}</Link>)}</div> : undefined}>
      {today.length ? "Until then, the current page still does this job:" : "Nothing to show here yet."}
    </EmptyState>
  );
}
