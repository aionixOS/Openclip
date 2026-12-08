"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { STATUS_META, ClipStatus, PublicationStatus } from "@/lib/library";

// The shared pieces live in components/ui; pages import everything from here.
export { Tabs } from "@/components/ui/Tabs";
export { Badge, PlatformBadge, TONES } from "@/components/ui/Badge";
export type { Tone } from "@/components/ui/Badge";
export { Toggle } from "@/components/ui/Toggle";
export { EmptyState } from "@/components/ui/EmptyState";
export { Skeleton, Loading } from "@/components/ui/Skeleton";
export { useToast, useConfirm } from "@/components/ui/Feedback";

export function StatusChip({ status, className = "" }: { status: ClipStatus | PublicationStatus; className?: string }) {
    const m = STATUS_META[status];
    return (
        <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${m.chip} ${className}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${m.dot}`} />
            {m.label}
        </span>
    );
}

async function writeClipboard(text: string) {
    try {
        await navigator.clipboard.writeText(text);
    } catch {
        // Clipboard API needs a secure context; localhost qualifies, this is the fallback for LAN access.
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
    }
}

export function CopyButton({ text, label = "Copy", className = "", primary = false }: { text: string; label?: string; className?: string; primary?: boolean }) {
    const [copied, setCopied] = useState(false);
    const base = primary
        ? "bg-primary text-white hover:bg-primary/90 shadow-[0_0_24px_rgba(46,29,237,0.35)]"
        : "bg-white/5 text-slate-200 ring-1 ring-inset ring-white/10 hover:bg-white/10";
    return (
        <button
            type="button"
            onClick={async (e) => {
                e.stopPropagation();
                await writeClipboard(text);
                setCopied(true);
                setTimeout(() => setCopied(false), 1400);
            }}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all active:scale-[0.97] ${base} ${className}`}
            aria-label={`${label} to clipboard`}
        >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
            <span aria-live="polite">{copied ? "Copied" : label}</span>
        </button>
    );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
    return (
        <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div>
                <h1 className="text-3xl font-bold tracking-tight text-white">{title}</h1>
                {subtitle && <p className="mt-1 text-sm text-slate-400">{subtitle}</p>}
            </div>
            {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
    );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
    return (
        <div role="alert" className="mb-6 flex items-center justify-between gap-4 rounded-xl bg-rose-500/10 px-4 py-3 text-sm text-rose-200 ring-1 ring-inset ring-rose-400/30">
            <span>{message}</span>
            {onRetry && (
                <button onClick={onRetry} className="rounded-lg bg-rose-500/20 px-3 py-1 text-xs font-semibold hover:bg-rose-500/30">
                    Retry
                </button>
            )}
        </div>
    );
}

// Width lives outside fieldCls: Tailwind orders w-full after w-auto, so a shared w-full can't be overridden.
export const fieldCls =
    "rounded-lg bg-white/[0.04] px-3 py-2 text-sm text-white ring-1 ring-inset ring-white/10 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/70 transition [color-scheme:dark]";
export const inputCls = `w-full ${fieldCls}`;
export const btnCls =
    "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition active:scale-[0.98] disabled:opacity-50 disabled:pointer-events-none";
export const btnPrimary = `${btnCls} bg-primary text-white hover:bg-primary/90 shadow-[0_0_24px_rgba(46,29,237,0.35)]`;
export const btnGhost = `${btnCls} bg-white/5 text-slate-200 ring-1 ring-inset ring-white/10 hover:bg-white/10`;
export const card = "rounded-2xl bg-white/[0.03] ring-1 ring-inset ring-white/[0.08]";
