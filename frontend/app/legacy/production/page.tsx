"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ListChecks, Loader2, Play, RotateCcw } from "lucide-react";
import { Job, Run, ProductionStatus, getProductionStatus, setProductionConfig, runNow, listJobs, listRuns, retryJob, fmtDate } from "@/lib/library";
import { PageHeader, ErrorBanner, fieldCls, btnPrimary, btnGhost, card, Badge, Tabs, Toggle, EmptyState, Skeleton, useToast } from "@/components/library/ui";
import type { Tone } from "@/components/library/ui";

const JOB_TONE: Record<string, Tone> = { done: "success", error: "danger", queued: "neutral" }; // anything else is in progress
const ACTIVE = ["pending", "downloading", "transcribing", "analyzing", "processing"];
type JobFilter = "all" | "active" | "error";
const EMPTY: Record<JobFilter, string> = { all: "No jobs yet", active: "Nothing running or queued", error: "No failed jobs" };

export default function ProductionPage() {
    const [status, setStatus] = useState<ProductionStatus | null>(null);
    const [jobs, setJobs] = useState<Job[] | null>(null);
    const [runs, setRuns] = useState<Run[]>([]);
    const [cfg, setCfg] = useState<{ enabled: boolean; time: string } | null>(null);
    const [error, setError] = useState("");
    const [busy, setBusy] = useState<"" | "save" | "run">("");
    const [retrying, setRetrying] = useState("");
    const [jobFilter, setJobFilter] = useState<JobFilter>("all");
    const toast = useToast();
    const inFlight = useRef(false);

    const load = useCallback(async () => {
        if (inFlight.current) return; // a slow response never stacks a second request behind it
        inFlight.current = true;
        try {
            const [s, j, r] = await Promise.all([getProductionStatus(), listJobs(), listRuns()]);
            setStatus(s);
            setJobs(j);
            setRuns(r);
            setCfg((c) => c ?? { enabled: s.enabled, time: s.time });
            setError("");
        } catch (e) {
            setError(`Couldn't load production status: ${(e as Error).message}`);
        } finally {
            inFlight.current = false;
        }
    }, []);

    useEffect(() => {
        load();
        const t = setInterval(() => document.visibilityState === "visible" && load(), 5000); // no polling in a background tab
        return () => clearInterval(t);
    }, [load]);

    const saveCfg = async () => {
        if (!cfg) return;
        setBusy("save");
        try {
            await setProductionConfig(cfg.enabled, cfg.time);
            toast({ message: cfg.enabled ? `Schedule saved: every night at ${cfg.time}.` : "Nightly production turned off." });
            load();
        } catch (e) { toast({ tone: "error", message: `Couldn't save the schedule: ${(e as Error).message}` }); } finally { setBusy(""); }
    };

    const startNow = async () => {
        setBusy("run");
        try {
            const r = await runNow();
            toast({ message: r.queued ? `Queued ${r.queued} job${r.queued === 1 ? "" : "s"}. ${r.summary.join(" · ")}` : `Nothing new to cut. ${r.summary.join(" · ")}` });
            load();
        } catch (e) { toast({ tone: "error", message: `Run failed to start: ${(e as Error).message}` }); } finally { setBusy(""); }
    };

    const retry = async (id: string) => {
        setRetrying(id);
        try { await retryJob(id); await load(); } catch (e) { toast({ tone: "error", message: `Retry failed: ${(e as Error).message}` }); } finally { setRetrying(""); }
    };

    const match = (j: Job, f: JobFilter) => f === "all" || (f === "error" ? j.status === "error" : [...ACTIVE, "queued"].includes(j.status));
    const shown = (jobs ?? []).filter((j) => match(j, jobFilter));
    const dirty = cfg && status && (cfg.enabled !== status.enabled || cfg.time !== status.time);

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader
                title="Production"
                subtitle="Nightly petal cutting across all active channels."
                actions={<button onClick={startNow} disabled={!!busy} className={btnPrimary}>{busy === "run" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />} {busy === "run" ? "Looking for new videos…" : "Run now"}</button>}
            />
            {error && <ErrorBanner message={error} onRetry={load} />}

            <div className="grid gap-4 lg:grid-cols-3">
                {/* Schedule */}
                <div className={`${card} p-5`}>
                    <h2 className="mb-4 font-semibold text-white">Schedule</h2>
                    {cfg ? (
                        <div className="flex flex-col gap-4">
                            <div className="flex items-center justify-between gap-3 text-sm text-slate-300">
                                <label htmlFor="nightly">Run every night</label>
                                <Toggle id="nightly" checked={cfg.enabled} onChange={(v) => setCfg({ ...cfg, enabled: v })} label="Run every night" />
                            </div>
                            <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
                                Start time
                                <input type="time" value={cfg.time} onChange={(e) => setCfg({ ...cfg, time: e.target.value })} className={fieldCls} />
                            </label>
                            <p className="text-xs text-slate-500">Videos per night, petals per video and live recording are set per channel. The Mac must be awake and Content Garden running at this time.</p>
                            <button onClick={saveCfg} disabled={!dirty || !!busy} className={btnGhost}>{busy === "save" ? "Saving…" : "Save schedule"}</button>
                        </div>
                    ) : !error && <Skeleton className="h-32" />}
                </div>

                {/* Now */}
                <div className={`${card} p-5 lg:col-span-2`}>
                    <h2 className="mb-4 font-semibold text-white">Now</h2>
                    {status ? (
                        <div className="grid gap-4 sm:grid-cols-3">
                            <div>
                                <p className="text-xs uppercase tracking-wider text-slate-500">State</p>
                                <p className="mt-1 flex items-center gap-2 font-semibold text-white">
                                    {status.running && <Loader2 className="h-4 w-4 animate-spin text-violet-300" />}
                                    {status.running ? "Producing" : status.queued ? "Waiting" : "Idle"}
                                </p>
                            </div>
                            <div>
                                <p className="text-xs uppercase tracking-wider text-slate-500">Queue</p>
                                <p className="mt-1 font-semibold text-white">{status.queued} queued · {status.failed} failed</p>
                            </div>
                            <div>
                                <p className="text-xs uppercase tracking-wider text-slate-500">Next run</p>
                                <p className="mt-1 font-semibold text-white">{status.enabled ? fmtDate(status.next_run_at) : "Off"}</p>
                            </div>
                            {status.current_job && (
                                <div className="rounded-xl bg-primary/10 p-3 ring-1 ring-inset ring-primary/25 sm:col-span-3">
                                    <p className="truncate text-sm font-semibold text-white">{status.current_job.title ?? "Untitled job"}</p>
                                    <p className="text-xs capitalize text-violet-200">{status.current_job.status} · started {fmtDate(status.current_job.started_at)}</p>
                                </div>
                            )}
                        </div>
                    ) : !error && <Skeleton className="h-16" />}
                    {runs.length > 0 && (
                        <div className="mt-5">
                            <p className="mb-2 text-xs uppercase tracking-wider text-slate-500">Recent runs</p>
                            <ul className="flex flex-col gap-1.5 text-sm">
                                {runs.slice(0, 5).map((r) => (
                                    <li key={r.id} className="flex flex-wrap gap-x-3 text-slate-300">
                                        <span className="text-white">{fmtDate(r.started_at)}</span>
                                        <span className="capitalize text-slate-500">{r.trigger} · {r.status}</span>
                                        <span className="min-w-0 truncate text-slate-400">{r.summary}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                </div>
            </div>

            {/* Jobs */}
            <div className="mb-3 mt-10 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg font-semibold text-white">Jobs</h2>
                <Tabs pills label="Filter jobs" value={jobFilter} onChange={setJobFilter} items={(["all", "active", "error"] as const).map((f) => ({
                    id: f, label: f === "error" ? "Failed" : f === "active" ? "Active" : "All", count: jobs ? jobs.filter((j) => match(j, f)).length : undefined,
                }))} />
            </div>
            {jobs === null ? (
                !error && <div role="status" aria-label="Loading jobs" className={`${card} space-y-3 p-5`}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10" />)}</div>
            ) : shown.length === 0 ? (
                <EmptyState icon={ListChecks} title={EMPTY[jobFilter]}>
                    {jobFilter === "all" ? "Press Run now, or wait for tonight's run, to cut petals from new videos." : "Switch to All to see every job."}
                </EmptyState>
            ) : (
                <div className={`${card} overflow-x-auto`}>
                    <table className="w-full min-w-[760px] text-sm">
                        <thead>
                            <tr className="border-b border-white/[0.06] text-left text-[11px] uppercase tracking-wider text-slate-500">
                                <th className="px-5 py-3 font-semibold">Source video</th>
                                <th className="px-3 py-3 font-semibold">Channel</th>
                                <th className="px-3 py-3 font-semibold">Status</th>
                                <th className="px-3 py-3 text-right font-semibold">Petals</th>
                                <th className="px-3 py-3 font-semibold">Queued</th>
                                <th className="px-5 py-3"><span className="sr-only">Actions</span></th>
                            </tr>
                        </thead>
                        <tbody>
                            {shown.map((j) => (
                                <tr key={j.id} className="border-b border-white/[0.04] align-top last:border-0">
                                    <td className="max-w-[360px] px-5 py-3">
                                        <a href={j.youtube_url} target="_blank" rel="noreferrer" className="line-clamp-1 font-medium text-white hover:underline">{j.title ?? j.youtube_url}</a>
                                        {j.error && <p className="mt-1 line-clamp-2 text-xs text-rose-300" title={j.error}>{j.error}</p>}
                                    </td>
                                    <td className="px-3 py-3 text-slate-300">{j.channel_name ?? "Manual"}{j.kind === "live" && <Badge tone="danger" className="ml-1.5">Live</Badge>}</td>
                                    <td className="px-3 py-3">
                                        <Badge tone={JOB_TONE[j.status] ?? "accent"} icon={ACTIVE.includes(j.status) ? <Loader2 className="h-3 w-3 animate-spin" /> : undefined} className="capitalize">
                                            {j.status === "error" ? "Failed" : j.status}
                                        </Badge>
                                    </td>
                                    <td className="px-3 py-3 text-right tabular-nums text-slate-200">{j.clip_count}</td>
                                    <td className="px-3 py-3 text-slate-400">{fmtDate(j.queued_at ?? j.created_at)}</td>
                                    <td className="px-5 py-3 text-right">
                                        {j.status === "error" && (
                                            <button onClick={() => retry(j.id)} disabled={retrying === j.id} aria-busy={retrying === j.id}
                                                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-slate-300 hover:bg-white/5 hover:text-white disabled:opacity-60">
                                                {retrying === j.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />} {retrying === j.id ? "Retrying…" : "Retry"}
                                            </button>
                                        )}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
        </div>
    );
}
