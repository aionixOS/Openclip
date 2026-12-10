"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, ChevronLeft, ChevronRight, Copy, X } from "lucide-react";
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

// An Instagram post or reel, or a YouTube video, as its embed URL; null for any other link.
export const embedUrl = (url: string) => {
    const ig = url.match(/instagram\.com\/(?:[\w.]+\/)?(?:p|reels?)\/([\w-]+)/);
    if (ig) return `https://www.instagram.com/p/${ig[1]}/embed/`;
    const yt = url.match(/(?:youtube\.com\/(?:watch\?v=|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/);
    return yt ? `https://www.youtube.com/embed/${yt[1]}?autoplay=1` : null;
};

function ReelDialog({ url, onClose }: { url: string; onClose: () => void }) {
    const ref = useRef<HTMLDialogElement>(null);
    useEffect(() => { ref.current?.showModal(); }, []);
    return (
        <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && ref.current.close()} aria-label="Video preview"
            className="m-auto rounded-2xl bg-slate-950 p-0 text-white ring-1 ring-white/10 backdrop:bg-black/70">
            <div className="flex items-center justify-between gap-4 px-4 py-2 text-sm">
                <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-slate-300 hover:text-white">Open on {url.includes("instagram.com") ? "Instagram" : "YouTube"}<ArrowUpRight aria-hidden className="h-3.5 w-3.5" /></a>
                <button onClick={() => ref.current?.close()} aria-label="Close preview" className="rounded-full p-1 text-slate-400 hover:bg-white/10 hover:text-white"><X className="h-4 w-4" /></button>
            </div>
            <iframe src={embedUrl(url)!} title="Video preview" allow="autoplay; encrypted-media; picture-in-picture; clipboard-write" allowFullScreen
                className={`block ${url.includes("instagram.com") ? "h-[min(80vh,760px)] w-[min(92vw,420px)] bg-white" : "aspect-video w-[min(92vw,960px)] bg-black"}`} />
        </dialog>
    );
}

// Instagram and YouTube links open in a popup on the page (Cmd/Ctrl/Shift-click or middle-click still opens the site); other links stay links.
export function useReelPreview() {
    const [url, setUrl] = useState<string | null>(null);
    const preview = (href: string) => (e: React.MouseEvent) => {
        if (!embedUrl(href) || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
        e.preventDefault();
        setUrl(href);
    };
    return { preview, dialog: url ? <ReelDialog url={url} onClose={() => setUrl(null)} /> : null };
}

// Our own media (a reel, a post, a carousel's slides) full screen: one piece at a time, fitted to the window,
// stepped with the arrows or ←/→. A modal <dialog> makes the page behind it inert; Escape and a backdrop click close it.
export function MediaPreview({ pieces, start = 0, label, onClose }: { pieces: { src: string; video: boolean; poster?: string }[]; start?: number; label: string; onClose: () => void }) {
    const ref = useRef<HTMLDialogElement>(null);
    const [i, setI] = useState(start);
    const n = pieces.length;
    const go = (d: number) => setI((k) => (k + d + n) % n);
    useEffect(() => { ref.current?.showModal(); }, []);
    const p = pieces[i];
    const nav = "absolute top-1/2 -translate-y-1/2 rounded-full bg-white/10 p-3 text-white ring-1 ring-white/15 backdrop-blur hover:bg-white/20";
    return (
        <dialog ref={ref} onClose={onClose} aria-label={`${label}: preview`}
            onClick={(e) => e.target === e.currentTarget && ref.current?.close()}
            onKeyDown={(e) => { if (n > 1 && e.key === "ArrowRight") go(1); if (n > 1 && e.key === "ArrowLeft") go(-1); }}
            className="m-0 h-screen max-h-none w-screen max-w-none bg-black/95 p-0 text-white backdrop:bg-black/80">
            <div onClick={(e) => e.target === e.currentTarget && ref.current?.close()} className="relative grid h-full w-full place-items-center">
                {p.video
                    ? <video key={p.src} src={p.src} poster={p.poster} controls autoPlay playsInline className="max-h-[92vh] max-w-[92vw] rounded-xl bg-black object-contain" />
                    // eslint-disable-next-line @next/next/no-img-element
                    : <img key={p.src} src={p.src} alt={`${label}, ${i + 1} of ${n}`} className="max-h-[92vh] max-w-[92vw] rounded-xl object-contain shadow-2xl" />}
                <button onClick={() => ref.current?.close()} aria-label="Close preview" className="absolute right-4 top-4 rounded-full bg-white/10 p-2 text-white ring-1 ring-white/15 hover:bg-white/20"><X className="h-5 w-5" /></button>
                {n > 1 && <>
                    <button onClick={() => go(-1)} aria-label="Previous" className={`${nav} left-4`}><ChevronLeft className="h-6 w-6" /></button>
                    <button onClick={() => go(1)} aria-label="Next" className={`${nav} right-4`}><ChevronRight className="h-6 w-6" /></button>
                    <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-full bg-black/60 px-4 py-2 text-sm ring-1 ring-white/10">
                        <span aria-live="polite" className="tabular-nums text-slate-200">{i + 1} / {n}</span>
                        <span className="flex gap-1.5">{pieces.map((_, k) => <button key={k} onClick={() => setI(k)} aria-label={`Show ${k + 1}`} className={`h-2 w-2 rounded-full ${k === i ? "bg-white" : "bg-white/30 hover:bg-white/60"}`} />)}</span>
                    </div>
                </>}
            </div>
        </dialog>
    );
}
