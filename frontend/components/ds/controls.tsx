"use client";
import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { focusRing } from "./primitives";

type Opt<T extends string> = { id: T; label: string; count?: number };

/** Filter-style toggle group: real buttons with aria-pressed. */
export function SegmentedControl<T extends string>({ options, value, onChange, label }: { options: Opt<T>[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-0.5 rounded-btn bg-panel2 p-0.5">
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}
          className={cn("m-press min-h-8 rounded-ctl px-3 text-meta font-medium", focusRing, o.id === value ? "bg-card text-ink shadow-ds-sm" : "text-muted hover:text-ink")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

const tabId = (base: string, id: string) => `${base}-tab-${id}`;
const panelId = (base: string, id: string) => `${base}-panel-${id}`;

/** Tablist with counts, roving tabindex and arrow/Home/End keys. Pair each panel with <TabPanel> using the same idBase. */
export function Tabs<T extends string>({ tabs, value, onChange, label, idBase }: { tabs: Opt<T>[]; value: T; onChange: (v: T) => void; label: string; idBase: string }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const onKey = (e: KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === value);
    const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (j === undefined) return;
    e.preventDefault();
    const t = tabs[(j + tabs.length) % tabs.length];
    onChange(t.id);
    refs.current[t.id]?.focus();
  };
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKey} className="flex flex-wrap gap-1 border-b border-line">
      {tabs.map((t) => {
        const on = t.id === value;
        return (
          <button key={t.id} ref={(el) => { refs.current[t.id] = el; }} type="button" role="tab" id={tabId(idBase, t.id)} aria-selected={on} aria-controls={panelId(idBase, t.id)} tabIndex={on ? 0 : -1} onClick={() => onChange(t.id)}
            className={cn("-mb-px inline-flex min-h-10 items-center gap-2 border-b-2 px-3 text-body font-medium", focusRing, on ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink")}>
            {t.label}
            {t.count !== undefined && <span className={cn("rounded-full px-1.5 text-meta tabular-nums", on ? "bg-accent-soft text-accent-text" : "bg-panel2 text-muted")}>{t.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({ idBase, id, active, children }: { idBase: string; id: string; active: boolean; children: ReactNode }) {
  return <div role="tabpanel" id={panelId(idBase, id)} aria-labelledby={tabId(idBase, id)} hidden={!active} tabIndex={0} className={focusRing}>{children}</div>;
}
