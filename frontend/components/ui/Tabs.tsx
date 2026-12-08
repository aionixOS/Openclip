"use client";

import { useRef } from "react";

export type TabItem<T extends string> = { id: T; label: React.ReactNode; count?: number };

/** One tab row for every page: role=tablist, roving tabIndex, ←/→/Home/End move and select (the WAI-ARIA tabs pattern).
 * `pills` is the smaller filter style (status chips); the default is the page-level tab style. */
export function Tabs<T extends string>({ items, value, onChange, label, pills = false, className = "" }: {
    items: TabItem<T>[]; value: T; onChange: (id: T) => void; label: string; pills?: boolean; className?: string;
}) {
    const refs = useRef<(HTMLButtonElement | null)[]>([]);
    const move = (i: number) => {
        const n = (i + items.length) % items.length;
        onChange(items[n].id);
        refs.current[n]?.focus();
    };
    const onKey = (e: React.KeyboardEvent, i: number) => {
        const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: items.length - 1 }[e.key];
        if (to === undefined) return;
        e.preventDefault();
        move(to);
    };
    return (
        <div role="tablist" aria-label={label} className={`flex flex-wrap gap-1.5 ${className}`}>
            {items.map((t, i) => {
                const on = t.id === value;
                const cls = pills
                    ? `rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset ${on ? "bg-white text-black ring-white" : "bg-white/[0.03] text-slate-300 ring-white/10 hover:bg-white/10"}`
                    : `rounded-lg px-4 py-2 text-sm font-semibold ${on ? "bg-white/10 text-white ring-1 ring-inset ring-white/15" : "text-slate-400 hover:bg-white/5 hover:text-slate-200"}`;
                return (
                    <button key={t.id} ref={(el) => { refs.current[i] = el; }} type="button" role="tab" aria-selected={on} tabIndex={on ? 0 : -1}
                        onClick={() => onChange(t.id)} onKeyDown={(e) => onKey(e, i)} className={`transition active:scale-[0.97] ${cls}`}>
                        {t.label}
                        {t.count !== undefined && <span className={`ml-1.5 tabular-nums ${on && pills ? "text-black/60" : "text-slate-500"}`}>{t.count}</span>}
                    </button>
                );
            })}
        </div>
    );
}
