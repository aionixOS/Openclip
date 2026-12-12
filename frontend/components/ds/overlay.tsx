"use client";
import { cloneElement, useEffect, useRef, useState, type ReactElement, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { IconButton } from "./primitives";

type TriggerProps = { onClick?: () => void; "aria-expanded"?: boolean; "aria-haspopup"?: "dialog"; ref?: React.Ref<HTMLElement> };

/** Click-to-open panel: closes on Esc and outside click, returns focus to the trigger on Esc. */
export function Popover({ trigger, label, align = "left", className, children }: {
  trigger: ReactElement<TriggerProps>; label: string; align?: "left" | "right"; className?: string; children: ReactNode | ((close: () => void) => ReactNode);
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const close = () => setOpen(false);
  return (
    <div ref={root} className="relative">
      {cloneElement(trigger, { onClick: () => setOpen((o) => !o), "aria-expanded": open, "aria-haspopup": "dialog", ref: btn })}
      {open && (
        <div role="dialog" aria-label={label} className={cn("m-pop absolute z-30 mt-2 overflow-hidden rounded-card border border-line bg-card shadow-ds", align === "right" ? "right-0" : "left-0", className)}>
          {typeof children === "function" ? children(close) : children}
        </div>
      )}
    </div>
  );
}

/** Edge drawer on a native <dialog>: focus trap, Esc and inert background come from the browser. */
export function Drawer({ open, onClose, title, side = "right", children }: { open: boolean; onClose: () => void; title: string; side?: "left" | "right"; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }} aria-label={title}
      className={cn("ds-dialog m-drawer m-0 h-dvh max-h-none w-[min(380px,100vw)] max-w-none border-line bg-panel p-0 text-ink shadow-ds", side === "right" ? "ml-auto border-l" : "mr-auto border-r")}>
      <div className="flex h-full flex-col gap-4 overflow-y-auto p-5">
        <div className="flex items-center gap-2.5">
          <h2 className="flex-1 text-[17px] font-semibold">{title}</h2>
          <IconButton icon="close" aria-label="Close" className="h-8 w-8 border-transparent bg-transparent" onClick={onClose} />
        </div>
        {children}
      </div>
    </dialog>
  );
}

