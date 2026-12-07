"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2, Play, RotateCcw } from "lucide-react";
import { Job, Run, ProductionStatus, getProductionStatus, setProductionConfig, runNow, listJobs, listRuns, retryJob, fmtDate } from "@/lib/library";
import { PageHeader, ErrorBanner, fieldCls, btnPrimary, btnGhost, card } from "@/components/library/ui";

const JOB_CHIP: Record<string, string> = {
    done: "bg-emerald-500/15 text-emerald-300 ring-emerald-400/30",
    error: "bg-rose-500/15 text-rose-300 ring-rose-400/30",
    queued: "bg-white/5 text-slate-300 ring-white/10",
};
const ACTIVE = ["pending", "downloading", "transcribing", "analyzing", "processing"];

export default function ProductionPage() {
    const [status, setStatus] = useState<ProductionStatus | null>(null);
    const [jobs, setJobs] = useState<Job[]>([]);
    const [runs, setRuns] = useState<Run[]>([]);
    const [cfg, setCfg] = useState<{ enabled: boolean; time: string } | null>(null);
    const [error, setError] = useState("");
    const [notice, setNotice] = useState("");
    const [busy, setBusy] = useState(false);
    const [jobFilter, setJobFilter] = useState<"all" | "error" | "active">("all");

    const load = useCallback(async () => {
        try {
            const [s, j, r] = await Promise.all([getProductionStatus(), listJobs(), listRuns()]);
            setStatus(s);
            setJobs(j);
            setRuns(r);
            setCfg((c) => c ?? { enabled: s.enabled, time: s.time });
            setError("");
        } catch (e) {
            setError(`Couldn't load production status: ${(e as Error).message}`);
        }
    }, []);

    useEffect(() => {
        load();
        const t = setInterval(load, 5000);
        return () => clearInterval(t);
    }, [load]);

    const saveCfg = async () => {
        if (!cfg) return;
        setBusy(true);
        try {
            await setProductionConfig(cfg.enabled, cfg.time);
            setNotice("Schedule saved");
            load();
        } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
    };

    const startNow = async () => {
        setBusy(true);
        setNotice("Looking for new flowers on every active channel…");
        try {
            const r = await runNow();
            setNotice(r.queued ? `Queued ${r.queued} job${r.queued === 1 ? "" : "s"}. ${r.summary.join(" · ")}` : `Nothing new to cut. ${r.summary.join(" · ")}`);
            load();
        } catch (e) { setError((e as Error).message); setNotice(""); } finally { setBusy(false); }
    };

    const retry = async (id: string) => {
        try { await retryJob(id); load(); } catch (e) { setError((e as Error).message); }
    };

    const shown = jobs.filter((j) => jobFilter === "all" || (jobFilter === "error" ? j.status === "error" : [...ACTIVE, "queued"].includes(j.status)));
    const dirty = cfg && status && (cfg.enabled !== status.enabled || cfg.time !== status.time);

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader
                title="Production"
                subtitle="Nightly petal cutting across all active channels."
                actions={<button onClick={startNow} disabled={busy} className={btnPrimary}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />} Run now</button>}
            />
            {error && <ErrorBanner message={error} onRetry={load} />}
            {notice && <div className="mb-6 rounded-xl bg-primary/10 px-4 py-3 text-sm text-violet-200 ring-1 ring-inset ring-primary/30" aria-live="polite">{notice}</div>}

            <div className="grid gap-4 lg:grid-cols-3">
                {/* Schedule */}
                <div className={`${card} p-5`}>
                    <h2 className="mb-4 font-semibold text-white">Schedule</h2>
                    {cfg ? (
                        <div className="flex flex-col gap-4">
                            <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
                                Run every night
                                <input type="checkbox" checked={cfg.enabled} onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })} className="h-5 w-5 accent-[#2e1ded]" />
                            </label>
                            <label className="flex items-center justify-between gap-3 text-sm text-slate-300">
                                Start time
                                <input type="time" value={cfg.time} onChange={(e) => setCfg({ ...cfg, time: e.target.value })} className={fieldCls} />
                            </label>
                            <p className="text-xs text-slate-500">Flowers per night, petals per flower and live recording are set per channel. The Mac must be awake and Content Garden running at this time.</p>
                            <button onClick={saveCfg} disabled={!dirty || busy} className={btnGhost}>Save schedule</button>
                        </div>
                    ) : <div className="h-32 animate-pulse rounded-xl bg-white/[0.04]" />}
                </div>

                {/* Now */}
                <div className={`${card} p-5 lg:col-span-2`}>
                    <h2 className="mb-4 font-semibold text-white">Now</h2>
                    {status && (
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
                    )}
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
                <div className="flex gap-1.5" role="tablist">
                    {(["all", "active", "error"] as const).map((f) => (
                        <button key={f} role="tab" aria-selected={jobFilter === f} onClick={() => setJobFilter(f)}
                            className={`rounded-full px-3 py-1.5 text-xs font-semibold capitalize transition ${jobFilter === f ? "bg-white text-black" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}>
                            {f === "error" ? "Failed" : f}
                        </button>
                    ))}
                </div>
            </div>
            <div className={`${card} overflow-x-auto`}>
                <table className="w-full min-w-[760px] text-sm">
                    <thead>
                        <tr className="border-b border-white/[0.06] text-left text-[11px] uppercase tracking-wider text-slate-500">
                            <th className="px-5 py-3 font-semibold">Flower</th>
                            <th className="px-3 py-3 font-semibold">Channel</th>
                            <th className="px-3 py-3 font-semibold">Status</th>
                            <th className="px-3 py-3 text-right font-semibold">Petals</th>
                            <th className="px-3 py-3 font-semibold">Queued</th>
                            <th className="px-5 py-3" />
                        </tr>
                    </thead>
                    <tbody>
                        {shown.map((j) => (
                            <tr key={j.id} className="border-b border-white/[0.04] align-top last:border-0">
                                <td className="max-w-[360px] px-5 py-3">
                                    <a href={j.youtube_url} target="_blank" rel="noreferrer" className="line-clamp-1 font-medium text-white hover:underline">{j.title ?? j.youtube_url}</a>
                                    {j.error && <p className="mt-1 line-clamp-2 text-xs text-rose-300" title={j.error}>{j.error}</p>}
                                </td>
                                <td className="px-3 py-3 text-slate-300">{j.channel_name ?? "Manual"}{j.kind === "live" && <span className="ml-1.5 text-[10px] font-bold uppercase text-rose-300">live</span>}</td>
                                <td className="px-3 py-3">
                                    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize ring-1 ring-inset ${JOB_CHIP[j.status] ?? "bg-violet-500/15 text-violet-300 ring-violet-400/30"}`}>
                                        {ACTIVE.includes(j.status) && <Loader2 className="h-3 w-3 animate-spin" />}{j.status}
                                    </span>
                                </td>
                                <td className="px-3 py-3 text-right tabular-nums text-slate-200">{j.clip_count}</td>
                                <td className="px-3 py-3 text-slate-400">{fmtDate(j.queued_at ?? j.created_at)}</td>
                                <td className="px-5 py-3 text-right">
                                    {j.status === "error" && (
                                        <button onClick={() => retry(j.id)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-slate-300 hover:bg-white/5 hover:text-white">
                                            <RotateCcw className="h-3.5 w-3.5" /> Retry
                                        </button>
                                    )}
                                </td>
                            </tr>
                        ))}
                        {shown.length === 0 && <tr><td colSpan={6} className="px-5 py-10 text-center text-slate-400">No jobs here.</td></tr>}
                    </tbody>
                </table>
            </div>
        </div>
    );
}
