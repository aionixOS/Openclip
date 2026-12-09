import { AtSign, Instagram, Youtube } from "lucide-react";

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";

export const TONES: Record<Tone, string> = {
    neutral: "bg-white/5 text-slate-300 ring-white/10",
    info: "bg-sky-500/15 text-sky-300 ring-sky-400/30",
    success: "bg-emerald-500/15 text-emerald-300 ring-emerald-400/30",
    warning: "bg-amber-500/15 text-amber-200 ring-amber-400/30",
    danger: "bg-red-500/15 text-red-300 ring-red-400/30",
    accent: "bg-violet-500/15 text-violet-300 ring-violet-400/30",
};

export function Badge({ tone = "neutral", icon, children, className = "" }: { tone?: Tone; icon?: React.ReactNode; children: React.ReactNode; className?: string }) {
    return (
        <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${TONES[tone]} ${className}`}>
            {icon}
            {children}
        </span>
    );
}

const PLATFORM: Record<string, { name: string; icon: typeof Youtube; cls: string }> = {
    youtube: { name: "YouTube", icon: Youtube, cls: "bg-red-500/10 text-red-300 ring-red-400/25" },
    instagram: { name: "Instagram", icon: Instagram, cls: "bg-fuchsia-500/10 text-fuchsia-300 ring-fuchsia-400/25" },
    threads: { name: "Threads", icon: AtSign, cls: "bg-white/5 text-slate-200 ring-white/15" },
};

/** Which platform a channel or post belongs to, the same way on every page. `account` adds the handle or channel name. */
export function PlatformBadge({ platform, account }: { platform: string; account?: string | null }) {
    const p = PLATFORM[platform] ?? { name: platform, icon: AtSign, cls: TONES.neutral };
    const Icon = p.icon;
    return (
        <span className={`inline-flex min-w-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${p.cls}`}>
            <Icon className="h-3 w-3 flex-none" aria-hidden />
            <span className="truncate">{p.name}{account ? `: ${account}` : ""}</span>
        </span>
    );
}
