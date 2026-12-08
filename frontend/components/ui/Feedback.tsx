"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { CheckCircle2, TriangleAlert, X } from "lucide-react";
import { useFocusTrap } from "./useFocusTrap";

// Toasts (what just happened, with Undo for reversible actions) and the confirm dialog (only for what can't be undone).
// One provider in app/layout.tsx; pages call useToast() / useConfirm().

type ToastIn = { message: string; tone?: "success" | "error"; action?: { label: string; onClick: () => void } };
type ToastItem = ToastIn & { id: number };
type ConfirmIn = { title: string; body?: React.ReactNode; confirmLabel: string; destructive?: boolean };

const ToastCtx = createContext<(t: ToastIn) => void>(() => {});
const ConfirmCtx = createContext<(c: ConfirmIn) => Promise<boolean>>(async () => false);
export const useToast = () => useContext(ToastCtx);
export const useConfirm = () => useContext(ConfirmCtx);

const DISMISS_MS = 5000;

function Toast({ t, onClose }: { t: ToastItem; onClose: () => void }) {
    const [paused, setPaused] = useState(false);
    useEffect(() => {
        if (paused || t.tone === "error") return; // an error stays until dismissed
        const id = setTimeout(onClose, t.action ? DISMISS_MS * 2 : DISMISS_MS); // an Undo gets longer to reach
        return () => clearTimeout(id);
    }, [paused, onClose, t.action, t.tone]);
    const Icon = t.tone === "error" ? TriangleAlert : CheckCircle2;
    return (
        <div onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}
            className="pointer-events-auto flex w-full items-center gap-3 rounded-xl bg-neutral-900/95 px-4 py-3 text-sm text-slate-100 shadow-2xl ring-1 ring-inset ring-white/10 [animation:riseIn_180ms_ease-out]">
            <Icon className={`h-4 w-4 flex-none ${t.tone === "error" ? "text-red-300" : "text-emerald-300"}`} aria-hidden />
            <span className="min-w-0 flex-1">{t.message}</span>
            {t.action && (
                <button onClick={() => { t.action!.onClick(); onClose(); }} className="rounded-md px-2 py-1 text-xs font-semibold text-sky-300 hover:bg-white/10">
                    {t.action.label}
                </button>
            )}
            <button onClick={onClose} aria-label="Dismiss" className="rounded-md p-1 text-slate-400 hover:bg-white/10 hover:text-white"><X className="h-3.5 w-3.5" /></button>
        </div>
    );
}

function ConfirmDialog({ c, onDone }: { c: ConfirmIn; onDone: (ok: boolean) => void }) {
    const box = useRef<HTMLDivElement>(null);
    useFocusTrap(box);
    const onKey = (e: React.KeyboardEvent) => { if (e.key === "Escape") onDone(false); };
    return (
        <div className="fixed inset-0 z-[70] grid place-items-center bg-black/70 p-4 [animation:fadeIn_120ms_ease-out]" onMouseDown={(e) => e.target === e.currentTarget && onDone(false)}>
            <div ref={box} role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" onKeyDown={onKey}
                className="w-full max-w-md rounded-2xl bg-neutral-950 p-6 ring-1 ring-inset ring-white/10 [animation:riseIn_160ms_ease-out]">
                <h2 id="confirm-title" className="text-lg font-semibold text-white">{c.title}</h2>
                {c.body && <div className="mt-2 text-sm text-slate-400">{c.body}</div>}
                <div className="mt-6 flex justify-end gap-2">
                    {/* Cancel takes focus: Enter on a destructive dialog should not destroy */}
                    <button data-autofocus onClick={() => onDone(false)} className="rounded-lg bg-white/5 px-4 py-2 text-sm font-semibold text-slate-200 ring-1 ring-inset ring-white/10 hover:bg-white/10">Cancel</button>
                    <button onClick={() => onDone(true)}
                        className={`rounded-lg px-4 py-2 text-sm font-semibold text-white ${c.destructive ? "bg-red-600 hover:bg-red-500" : "bg-primary hover:bg-primary/90"}`}>{c.confirmLabel}</button>
                </div>
            </div>
        </div>
    );
}

export function FeedbackProvider({ children }: { children: React.ReactNode }) {
    const [toasts, setToasts] = useState<ToastItem[]>([]);
    const [confirm, setConfirm] = useState<(ConfirmIn & { resolve: (ok: boolean) => void }) | null>(null);
    const seq = useRef(0);
    const toast = useCallback((t: ToastIn) => setToasts((all) => [...all.slice(-2), { ...t, id: ++seq.current }]), []); // at most 3
    const ask = useCallback((c: ConfirmIn) => new Promise<boolean>((resolve) => setConfirm({ ...c, resolve })), []);
    const close = useCallback((id: number) => setToasts((all) => all.filter((x) => x.id !== id)), []);
    return (
        <ToastCtx.Provider value={toast}>
            <ConfirmCtx.Provider value={ask}>
                {children}
                <div role="status" aria-live="polite" data-trap-allow className="pointer-events-none fixed bottom-4 right-4 z-[80] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2">
                    {toasts.map((t) => <Toast key={t.id} t={t} onClose={() => close(t.id)} />)}
                </div>
                {confirm && <ConfirmDialog c={confirm} onDone={(ok) => { confirm.resolve(ok); setConfirm(null); }} />}
            </ConfirmCtx.Provider>
        </ToastCtx.Provider>
    );
}
