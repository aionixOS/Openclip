"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Icon, type IconName } from "./icons";
import { Button, IconButton, focusRing } from "./primitives";

export function EmptyState({ icon, title, children, action }: { icon: IconName; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-card border border-dashed border-line2 px-6 py-10 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-btn bg-panel2 text-muted"><Icon name={icon} size={20} /></span>
      <h3 className="text-cardt">{title}</h3>
      {children && <p className="max-w-sm text-body text-muted">{children}</p>}
      {action}
    </div>
  );
}

/** Placeholder block. The surrounding region should carry aria-busy; this is decoration. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("m-sk h-4 rounded-btn", className)} />;
}

// ---- Toast (4.5 s, pauses on hover/focus, optional Undo) ----
type ToastOpts = { undo?: () => void };
type ToastItem = { id: number; message: string; undo?: () => void };
const ToastCtx = createContext<(message: string, opts?: ToastOpts) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const seq = useRef(0);
  const dismiss = useCallback((id: number) => setItems((l) => l.filter((t) => t.id !== id)), []);
  const push = useCallback((message: string, opts?: ToastOpts) => {
    setItems((l) => [...l.slice(-2), { id: ++seq.current, message, undo: opts?.undo }]);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div role="status" aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-6 z-[70] flex flex-col items-center gap-2">
        {items.map((t) => <ToastCard key={t.id} item={t} onDone={dismiss} />)}
      </div>
    </ToastCtx.Provider>
  );
}

function ToastCard({ item, onDone }: { item: ToastItem; onDone: (id: number) => void }) {
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (paused) return;
    const t = setTimeout(() => onDone(item.id), 4500);
    return () => clearTimeout(t);
  }, [paused, item.id, onDone]);
  return (
    <div onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}
      className="m-toast pointer-events-auto flex items-center gap-3 rounded-btn border border-line2 bg-card py-2 pl-4 pr-2 text-body shadow-ds">
      <Icon name="published" size={16} className="text-good" />
      <span>{item.message}</span>
      {item.undo && <Button variant="link" icon="undo" onClick={() => { item.undo?.(); onDone(item.id); }}>Undo</Button>}
      <IconButton icon="close" aria-label="Dismiss" className="h-8 w-8 border-transparent bg-transparent" onClick={() => onDone(item.id)} />
    </div>
  );
}

/** Native <dialog>: browser-provided focus trap, Esc to close, inert background. Focus returns to the opener on close. */
export function Dialog({ open, onClose, title, children, footer }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }} aria-labelledby="ds-dialog-title"
      className={cn("ds-dialog m-pop w-[min(480px,calc(100vw-32px))] rounded-dlg border border-line bg-card p-0 text-ink shadow-ds", focusRing)}>
      <div className="flex flex-col gap-3 p-5">
        <h2 id="ds-dialog-title" className="text-cardt">{title}</h2>
        <div className="text-body text-muted">{children}</div>
        {footer && <div className="mt-2 flex justify-end gap-2">{footer}</div>}
      </div>
    </dialog>
  );
}
