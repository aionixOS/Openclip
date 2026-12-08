import type { LucideIcon } from "lucide-react";

/** What a list shows when it has nothing: what would be here, and the one thing to do about it. */
export function EmptyState({ icon: Icon, title, children, action, tone = "neutral" }: {
    icon: LucideIcon; title: string; children?: React.ReactNode; action?: React.ReactNode; tone?: "neutral" | "danger";
}) {
    return (
        <div className="flex flex-col items-center rounded-2xl bg-white/[0.02] px-6 py-14 text-center ring-1 ring-inset ring-white/[0.06]">
            <span className={`mb-4 grid h-12 w-12 place-items-center rounded-full ring-1 ring-inset ${tone === "danger" ? "bg-red-500/10 text-red-300 ring-red-400/25" : "bg-white/5 text-slate-300 ring-white/10"}`}>
                <Icon className="h-5 w-5" aria-hidden />
            </span>
            <p className="text-base font-semibold text-white">{title}</p>
            {children && <p className="mt-1 max-w-md text-sm text-slate-400">{children}</p>}
            {action && <div className="mt-5">{action}</div>}
        </div>
    );
}
