"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, ArrowRight, CheckCircle2, Clock, Film, Loader2, Moon, Send, Sparkles, Tv, Users } from "lucide-react";
import { Dashboard, getDashboard, fmtDate, STATUS_META } from "@/lib/library";
import { readiness } from "@/lib/readiness";
import { PageHeader, ErrorBanner, card, Badge, EmptyState, Skeleton, btnPrimary } from "@/components/library/ui";
import type { Tone } from "@/components/library/ui";

const READINESS: Record<string, { label: string; tone: Tone }> = {
    low: { label: "Needs petals", tone: "danger" },
    ok: { label: "Enough for today", tone: "warning" },
    full: { label: "Well stocked", tone: "success" },
};

function Stat({ label, value, icon: Icon, accent, href }: { label: string; value: number | string; icon: React.ElementType; accent: string; href?: string }) {
    const body = (
        <div className={`${card} group flex h-full flex-col justify-between gap-4 p-5 transition hover:bg-white/[0.05]`}>
            <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">{label}</span>
                <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${accent}`}><Icon className="h-4 w-4" /></span>
            </div>
            <span className="text-3xl font-bold tabular-nums text-white">{value}</span>
        </div>
    );
    return href ? <Link href={href} className="block h-full rounded-2xl">{body}</Link> : body;
}

export default function DashboardPage() {
    const [d, setD] = useState<Dashboard | null>(null);
    const [error, setError] = useState("");

    const load = useCallback(async () => {
        try {
            setD(await getDashboard());
            setError("");
        } catch (e) {
            setError(`Couldn't load the dashboard: ${(e as Error).message}. Is the backend running?`);
        }
    }, []);

    useEffect(() => {
        load();
        const t = setInterval(() => document.visibilityState === "visible" && load(), 15000); // no polling in a background tab
        return () => clearInterval(t);
    }, [load]);

    const p = d?.production;

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader title="Dashboard" subtitle="What's ready to publish, and what tonight's production is doing." />
            {error && <ErrorBanner message={error} onRetry={load} />}

            {!d && !error ? (
                <div role="status" aria-label="Loading" className="grid grid-cols-2 gap-4 lg:grid-cols-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-32 rounded-2xl" />)}</div>
            ) : d && (
                <>
                    {/* Production status */}
                    <div className={`${card} mb-6 flex flex-col gap-4 p-5 sm:flex-row sm:items-center`}>
                        <span className={`flex h-11 w-11 flex-none items-center justify-center rounded-xl ${p?.running ? "bg-primary/20 text-violet-300" : "bg-white/5 text-slate-300"}`}>
                            {p?.running ? <Loader2 className="h-5 w-5 animate-spin" /> : <Moon className="h-5 w-5" />}
                        </span>
                        <div className="min-w-0 flex-1">
                            <p className="font-semibold text-white">
                                {p?.running ? `Producing: ${p.current_job?.title ?? "job"} (${p.current_job?.status})`
                                    : p?.queued ? `${p.queued} job${p.queued === 1 ? "" : "s"} queued`
                                    : "Production idle"}
                            </p>
                            <p className="text-sm text-slate-400">
                                {p?.enabled ? <>Next run <span className="text-slate-200">{fmtDate(p.next_run_at)}</span></> : "Nightly production is turned off"}
                                {p?.last_run && <> · Last run {fmtDate(p.last_run.started_at)} ({p.last_run.status})</>}
                            </p>
                        </div>
                        <Link href="/production" className="inline-flex items-center gap-1 text-sm font-semibold text-violet-300 hover:text-white">Production <ArrowRight className="h-4 w-4" /></Link>
                    </div>

                    {/* Stats */}
                    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                        <Stat label="Active channels" value={d.active_channels} icon={Tv} accent="bg-white/5 text-slate-300" href="/channels" />
                        <Stat label="Total petals" value={d.total_clips} icon={Film} accent="bg-white/5 text-slate-300" href="/library" />
                        <Stat label="Ready to publish" value={d.totals.ready} icon={Sparkles} accent="bg-violet-500/15 text-violet-300" href="/library?status=ready" />
                        <Stat label="Awaiting review" value={d.totals.generated} icon={Clock} accent="bg-slate-500/15 text-slate-300" href="/library?status=generated" />
                        <Stat label="Uploaded" value={d.totals.uploaded + d.totals.scheduled} icon={Send} accent="bg-sky-500/15 text-sky-300" href="/library?status=uploaded" />
                        <Stat label="Published" value={d.totals.published} icon={CheckCircle2} accent="bg-emerald-500/15 text-emerald-300" href="/library?status=published" />
                        <Stat label="Failed jobs" value={d.failed_jobs} icon={AlertTriangle} accent={d.failed_jobs ? "bg-rose-500/15 text-rose-300" : "bg-white/5 text-slate-400"} href="/production" />
                        <Stat label="Queued jobs" value={p?.queued ?? 0} icon={Loader2} accent="bg-white/5 text-slate-300" href="/production" />
                    </div>

                    {/* Channel breakdown */}
                    <h2 className="mb-3 mt-10 text-lg font-semibold text-white">Source channels</h2>
                    {d.channels.length === 0 ? (
                        <EmptyState icon={Users} title="No source channels yet" action={<Link href="/channels" className={btnPrimary}>Add a channel</Link>}>
                            Petals are cut from the flowers of the creators you add.
                        </EmptyState>
                    ) : (
                    <div className={`${card} overflow-x-auto`}>
                        <table className="w-full min-w-[640px] text-sm">
                            <thead>
                                <tr className="border-b border-white/[0.06] text-left text-[11px] uppercase tracking-wider text-slate-500">
                                    <th className="px-5 py-3 font-semibold">Channel</th>
                                    {(["generated", "ready", "uploaded", "published"] as const).map((s) => (
                                        <th key={s} className="px-3 py-3 text-right font-semibold">{STATUS_META[s].label}</th>
                                    ))}
                                    <th className="px-5 py-3 text-right font-semibold">Stock</th>
                                </tr>
                            </thead>
                            <tbody>
                                {d.channels.map((c) => {
                                    const r = READINESS[readiness(c)];
                                    return (
                                        <tr key={c.id} className="border-b border-white/[0.04] last:border-0 hover:bg-white/[0.02]">
                                            <td className="px-5 py-3">
                                                <Link href={`/library?channel=${c.id}`} className="font-semibold text-white hover:underline">{c.name}</Link>
                                                {!c.active && <Badge className="ml-2">Paused</Badge>}
                                            </td>
                                            {(["generated", "ready", "uploaded", "published"] as const).map((s) => (
                                                <td key={s} className="px-3 py-3 text-right tabular-nums text-slate-200">{c.counts[s] ?? 0}</td>
                                            ))}
                                            <td className="px-5 py-3 text-right">
                                                <Badge tone={r.tone}>{r.label}</Badge>
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                    )}
                </>
            )}
        </div>
    );
}
