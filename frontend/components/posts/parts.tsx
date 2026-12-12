"use client";
import { useCallback, useState } from "react";
import { Icon } from "@/components/ds/icons";
import { PlatformIcon } from "@/components/ds/icons";
import { useToast } from "@/components/ds/feedback";
import { approveInSlot, originalThumbUrl, restoreOriginal, setAsideOriginal, unapproveOriginal, type OriginalPublication as Row } from "@/lib/originals";
import { accountOf, platformOf, type Post } from "@/lib/posts";
import { useShellData } from "@/components/shell/data";
import { cn } from "@/lib/utils";

/** "Sat, 12 Dec, 18:00" in the viewer's own time zone. */
export const fmtSlot = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });

export function Thumb({ row, className }: { row: Row; className?: string }) {
  return row.has_thumbnail
    // eslint-disable-next-line @next/next/no-img-element
    ? <img src={`${originalThumbUrl(row.id)}?v=${encodeURIComponent(row.updated_at)}`} alt="" className={cn("flex-none rounded-ctl bg-thumb object-cover", className)} />
    : <span aria-hidden className={cn("flex flex-none items-center justify-center rounded-ctl bg-thumb text-muted", className)}><Icon name="reel" size={18} /></span>;
}

export function PlatformIcons({ rows }: { rows: Row[] }) {
  const seen = [...new Set(rows.map(platformOf))];
  return <span className="inline-flex items-center gap-1.5 text-muted">{seen.map((p) => <span key={p} title={p}><PlatformIcon platform={p} size={16} /><span className="sr-only">{p}</span></span>)}</span>;
}

/** Approve, set aside and restore with a toast and an Undo that really undoes it. One request per account, in order. */
export function usePostActions() {
  const { reload } = useShellData();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const msg = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

  const each = useCallback(async (rows: Row[], fn: (r: Row) => Promise<Row>) => {
    const done: { row: Row; after: Row }[] = [], failed: string[] = [];
    for (const row of rows) { try { done.push({ row, after: await fn(row) }); } catch (e) { failed.push(`${accountOf(row)}: ${msg(e)}`); } }
    return { done, failed };
  }, []);
  const run = useCallback(async (work: () => Promise<boolean>) => {
    setBusy(true); setError(null);
    try { return await work(); } finally { await reload(); setBusy(false); }
  }, [reload]);
  const undoWith = (fn: () => Promise<unknown>) => async () => { try { await fn(); } catch (e) { setError(`Couldn't undo: ${msg(e)}`); } reload(); };

  const approve = (rows: Row[]) => run(async () => {
    const { done, failed } = await each(rows, (r) => approveInSlot(r.id));
    if (failed.length) setError(failed.join(" · "));
    if (!done.length) return false;
    const first = done.map((d) => d.after.publish_at).filter(Boolean).sort()[0];
    toast(`Approved${first ? ` for ${fmtSlot(first)}` : ""}${done.length > 1 ? ` · ${done.length} accounts` : ""}`,
      { undo: undoWith(() => Promise.all(done.map((d) => unapproveOriginal(d.row.id, d.row.publish_at)))) });
    return !failed.length;
  });
  const setAside = (rows: Row[], label: string) => run(async () => {
    const { done, failed } = await each(rows, (r) => setAsideOriginal(r.id, label));
    if (failed.length) setError(failed.join(" · "));
    if (done.length) toast(label, { undo: undoWith(() => Promise.all(done.map((d) => restoreOriginal(d.row.id)))) });
    return !failed.length && done.length > 0;
  });
  const restore = (rows: Row[]) => run(async () => {
    const { done, failed } = await each(rows, (r) => restoreOriginal(r.id));
    if (failed.length) setError(failed.join(" · "));
    if (done.length) toast("Back in the approval queue");
    return !failed.length && done.length > 0;
  });
  return { approve, setAside, restore, busy, error, clearError: () => setError(null) };
}

export const approvable = (p: Post) => p.rows.filter((r) => r.status === "awaiting_approval" && r.problems.length === 0);
