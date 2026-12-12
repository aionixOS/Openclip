"use client";
import { useEffect, useId, useState, useSyncExternalStore, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Icon, type IconName } from "./icons";
import { Card, focusRing } from "./primitives";
import { SegmentedControl } from "./controls";

const RM = "(prefers-reduced-motion: reduce)";
const subRM = (cb: () => void) => { const m = window.matchMedia(RM); m.addEventListener("change", cb); return () => m.removeEventListener("change", cb); };
export const useReducedMotion = () => useSyncExternalStore(subRM, () => window.matchMedia(RM).matches, () => false);

/** Counts 0 → target in 800 ms, ease-out. Shows the target straight away under prefers-reduced-motion. */
export function useCountUp(target: number, ms = 800) {
  const [v, setV] = useState(0);
  const rm = useReducedMotion();
  useEffect(() => {
    if (rm) return;
    let raf = 0;
    const t0 = performance.now();
    const tick = (t: number) => {
      const p = Math.min(1, (t - t0) / ms);
      setV(Math.round(target * (1 - (1 - p) ** 3)));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, ms, rm]);
  return rm ? target : v;
}

/** Icon · label · value · one visual · one action. `emphasis` (accent border) marks the one tile to act on. */
export function KpiTile({ icon, label, value, unit, emphasis, children, action, className }: {
  icon: IconName; label: string; value: number; unit?: string; emphasis?: boolean; children?: ReactNode; action?: ReactNode; className?: string;
}) {
  const shown = useCountUp(value);
  return (
    <Card emphasis={emphasis ? "accent" : undefined} className={cn("flex flex-col gap-2.5 p-4", className)}>
      <div className="flex items-center gap-2.5">
        <span className={cn("flex h-[30px] w-[30px] items-center justify-center rounded-[9px]", emphasis ? "bg-accent-soft text-accent-text" : "bg-panel2 text-muted")}><Icon name={icon} size={15} /></span>
        <span className="text-meta text-muted">{label}</span>
      </div>
      <div className="text-[30px] font-semibold leading-none tracking-[-0.02em] tabular-nums" aria-label={`${value}${unit ? " " + unit : ""}`}>
        <span aria-hidden>{shown}</span>
        {unit && <span aria-hidden className="ml-1.5 text-body font-normal text-muted">{unit}</span>}
      </div>
      {children}
      {action}
    </Card>
  );
}

const C = 2 * Math.PI * 26; // circumference at r=26

export function ProgressRing({ value, label, size = 64, children }: { value: number; label: string; size?: number; children?: ReactNode }) {
  const v = Math.min(1, Math.max(0, value));
  return (
    <div role="img" aria-label={`${label}: ${Math.round(v * 100)}%`} className="relative inline-flex items-center justify-center" style={{ width: size, height: size }}>
      <svg aria-hidden viewBox="0 0 64 64" width={size} height={size} className="-rotate-90">
        <circle cx="32" cy="32" r="26" fill="none" stroke="var(--panel2)" strokeWidth="6" />
        <circle cx="32" cy="32" r="26" fill="none" stroke="var(--accent)" strokeWidth="6" strokeLinecap="round" strokeDasharray={C} strokeDashoffset={C * (1 - v)} className="m-ring" style={{ ["--c" as string]: C }} />
      </svg>
      <span aria-hidden className="absolute text-meta font-semibold tabular-nums">{children ?? `${Math.round(v * 100)}%`}</span>
    </div>
  );
}

/** Single horizontal bar. Grey by default; accent only when this is the thing to act on. */
export function Meter({ value, max = 1, label, emphasis }: { value: number; max?: number; label: string; emphasis?: boolean }) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value} className="h-2 rounded-full bg-panel2">
      <div className={cn("m-gx h-2 rounded-full", emphasis ? "bg-accent" : "bg-bar")} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Parts of a whole. Always has a legend (colour is never the only cue). */
export function SegmentedBar({ segments, label }: { segments: { label: string; value: number; color: string }[]; label: string }) {
  const total = segments.reduce((s, x) => s + x.value, 0);
  return (
    <div>
      <div role="img" aria-label={`${label}: ${segments.map((s) => `${s.label} ${s.value}`).join(", ")}`} className="flex h-2 gap-0.5 overflow-hidden rounded-full bg-panel2">
        {segments.filter((s) => s.value > 0).map((s, i) => (
          <div key={s.label} className="m-gx h-2 first:rounded-l-full last:rounded-r-full" style={{ width: `${(s.value / total) * 100}%`, background: s.color, ["--i" as string]: i }} />
        ))}
      </div>
      <ul className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1">
        {segments.map((s) => (
          <li key={s.label} className="inline-flex items-center gap-1.5 text-meta text-muted">
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: s.color }} />
            {s.label} <span className="font-medium tabular-nums text-ink">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export type Column<R> = { key: string; header: string; cell: (r: R) => ReactNode; align?: "right"; className?: string };

/** Real <table>: first column is the row header, caption is announced, wide tables scroll inside their own focusable region. */
export function DataTable<R>({ columns, rows, rowKey, caption, empty }: { columns: Column<R>[]; rows: R[]; rowKey: (r: R) => string; caption: string; empty?: ReactNode }) {
  if (rows.length === 0 && empty) return <>{empty}</>;
  return (
    <div tabIndex={0} role="region" aria-label={caption} className={cn("overflow-x-auto rounded-card border border-line bg-card", focusRing)}>
      <table className="w-full border-separate border-spacing-0 text-body">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{columns.map((c) => <th key={c.key} scope="col" className={cn("border-b border-line px-3.5 py-2.5 text-left text-meta font-medium text-muted", c.align === "right" && "text-right")}>{c.header}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} className="group">
              {columns.map((c, i) => {
                const cls = cn("border-b border-line px-3.5 py-3 group-last:border-b-0 group-hover:bg-panel2 transition-colors", c.align === "right" && "text-right", c.className);
                return i === 0 ? <th key={c.key} scope="row" className={cn(cls, "text-left font-medium")}>{c.cell(r)}</th> : <td key={c.key} className={cls}>{c.cell(r)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export type Bar = { label: string; value: number; highlight?: boolean };

/** Bars ≤ 24 px, 4 px rounded data end, square at the baseline, hairline axes. Tooltip on hover and focus; table view built in. */
export function BarChart({ data, title, unit = "", onBarClick, height = 120 }: { data: Bar[]; title: string; unit?: string; onBarClick?: (b: Bar) => void; height?: number }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const id = useId();
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <figure aria-label={title} className="m-0 flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <figcaption className="text-cardt">{title}</figcaption>
        <SegmentedControl label={`${title} view`} value={view} onChange={setView} options={[{ id: "chart", label: "Chart" }, { id: "table", label: "Table" }]} />
      </div>
      {view === "table" ? (
        <DataTable caption={`${title} as a table`} rows={data} rowKey={(r) => r.label} columns={[
          { key: "l", header: "Stage", cell: (r) => r.label },
          { key: "v", header: unit ? `Count (${unit})` : "Count", align: "right", cell: (r) => <span className="tabular-nums">{r.value}</span> },
        ]} />
      ) : (
        <div className="relative">
          <span aria-hidden className="absolute left-0 top-0 -translate-y-1/2 pr-1 text-meta tabular-nums text-muted bg-card">{max}</span>
          <div aria-hidden className="absolute left-6 right-0 top-0 border-t border-line" />
          <div className="ml-6 flex items-end justify-around border-b border-line2" style={{ height }}>
            {data.map((b, i) => {
              const tip = `${b.label}: ${b.value}${unit ? " " + unit : ""}`;
              const bar = (
                <span className={cn("m-gy block w-6 max-w-full rounded-t-[4px]", b.highlight ? "bg-accent" : "bg-bar")} style={{ height: `${Math.max((b.value / max) * 100, b.value > 0 ? 2 : 0)}%`, ["--i" as string]: i }} />
              );
              const common = "group relative flex h-full flex-1 items-end justify-center";
              return (
                <div key={b.label} className="flex h-full flex-1 flex-col">
                  {onBarClick ? (
                    <button type="button" aria-label={tip} onClick={() => onBarClick(b)} className={cn(common, focusRing, "rounded-t-ctl hover:bg-panel2")}>{bar}<Tip text={tip} /></button>
                  ) : (
                    <div role="img" tabIndex={0} aria-label={tip} aria-describedby={`${id}-${i}`} className={cn(common, focusRing, "rounded-t-ctl")}>{bar}<Tip text={tip} id={`${id}-${i}`} /></div>
                  )}
                </div>
              );
            })}
          </div>
          <div className="ml-6 flex justify-around pt-2">{data.map((b) => <span key={b.label} className="flex-1 text-center text-meta text-muted">{b.label}</span>)}</div>
        </div>
      )}
    </figure>
  );
}

function Tip({ text, id }: { text: string; id?: string }) {
  return <span aria-hidden id={id} className="pointer-events-none absolute -top-8 left-1/2 z-10 -translate-x-1/2 whitespace-nowrap rounded-ctl bg-ink px-2 py-1 text-[12px] font-medium text-panel opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">{text}</span>;
}
