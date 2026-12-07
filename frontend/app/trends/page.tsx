"use client";

import { useCallback, useEffect, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card } from "@/components/library/ui";
import { ChannelTrends, TrendVideo, listTrends, queueTrend, refreshTrends, setTrendKeywords } from "@/lib/trends";

const n = (x: number) => (x >= 1e6 ? `${(x / 1e6).toFixed(1)}M` : x >= 1e3 ? `${Math.round(x / 1e3)}K` : String(x));

function Videos({ title, items, metric, onQueue }: { title: string; items: TrendVideo[]; metric: (v: TrendVideo) => string; onQueue: (v: TrendVideo) => void }) {
    if (!items.length) return null;
    return (
        <section>
            <h3 className="mb-2 text-sm font-semibold text-white">{title}</h3>
            <ul className="divide-y divide-white/[0.06] text-sm">
                {items.map((v) => (
                    <li key={v.id} className="flex items-center gap-3 py-2">
                        <span className="w-24 flex-none font-mono text-xs text-emerald-300">{metric(v)}</span>
                        <a href={v.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-slate-200 hover:text-white">{v.title}
                            <span className="ml-2 text-xs text-slate-500">{v.channel} · {n(v.views)} views</span><ExternalLink className="ml-1 inline h-3 w-3 text-slate-500" /></a>
                        {v.tracked_channel_id && !v.live_now && <button onClick={() => onQueue(v)} className={`${btnGhost} !py-1 text-xs`}>Cut petals</button>}
                    </li>
                ))}
            </ul>
        </section>
    );
}

export default function TrendsPage() {
    const [rows, setRows] = useState<ChannelTrends[] | null>(null);
    const [error, setError] = useState("");
    const [notice, setNotice] = useState("");
    const [busy, setBusy] = useState("");
    const load = useCallback(async () => {
        try { setRows(await listTrends()); setError(""); } catch (e) { setError((e as Error).message); }
    }, []);
    useEffect(() => { load(); }, [load]);

    const refresh = async (id: string) => {
        setBusy(id);
        try { await refreshTrends(id); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(""); }
    };
    const queue = async (v: TrendVideo) => {
        try {
            const r = await queueTrend(v.id);
            setNotice(r.queued.length ? `Queued "${v.title}" for cutting (${r.queued.join(", ")}). Petals still need your approval.` : `"${v.title}" is already queued or doesn't match this creator's title filters.`);
        } catch (e) { setError((e as Error).message); }
    };

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader title="Trends" subtitle="What's taking off in each channel's niche, from YouTube. Refreshes daily after 09:00; a manual refresh spends from the same daily quota cap." />
            {error && <ErrorBanner message={error} onRetry={load} />}
            {notice && <p role="status" className="mb-3 rounded-xl bg-emerald-500/10 px-4 py-2 text-sm text-emerald-200 ring-1 ring-inset ring-emerald-400/20">{notice}</p>}
            <div className="flex flex-col gap-6">
                {rows?.map((d) => (
                    <div key={d.destination_id} className={`${card} flex flex-col gap-5 p-5`}>
                        <div className="flex flex-wrap items-center gap-3">
                            <h2 className="text-lg font-semibold text-white">{d.name} <span className="text-xs font-normal text-slate-500">{d.platform}</span></h2>
                            <input key={d.keywords} defaultValue={d.keywords} placeholder="niche keywords, e.g. GTA 6, Kai Cenat" aria-label={`Niche keywords for ${d.name}`}
                                onBlur={async (e) => { if (e.target.value !== d.keywords) { try { await setTrendKeywords(d.destination_id, e.target.value); load(); } catch (err) { setError((err as Error).message); } } }}
                                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} className={`${inputCls} !w-80 text-sm`} />
                            <button onClick={() => refresh(d.destination_id)} disabled={busy === d.destination_id || !d.keywords} className={`${btnPrimary} ml-auto !py-1.5 text-xs disabled:opacity-40`}>
                                <RefreshCw className={`h-3.5 w-3.5 ${busy === d.destination_id ? "animate-spin" : ""}`} /> Refresh</button>
                        </div>
                        {d.results ? (
                            <>
                                <p className="text-xs text-slate-500">Updated {d.results.fetched_at}{d.results.notes.map((x) => <span key={x} className="ml-2 text-amber-300">· {x}</span>)}</p>
                                <Videos title="Live now" items={d.results.live} metric={(v) => `${n(v.viewers)} watching`} onQueue={queue} />
                                <Videos title="Taking off (trending, gaming)" items={d.results.taking_off} metric={(v) => `${n(v.views_per_h)}/h`} onQueue={queue} />
                                <Videos title="Shorts beating their channel (7 days)" items={d.results.formats} metric={(v) => `${v.outlier}× avg`} onQueue={queue} />
                                {!!d.results.hashtags.length && <section>
                                    <h3 className="mb-2 text-sm font-semibold text-white">Hashtags on those Shorts</h3>
                                    <p className="flex flex-wrap gap-2">{d.results.hashtags.map((h) => <span key={h.tag} className="rounded-lg bg-white/[0.05] px-2 py-1 font-mono text-xs text-slate-200" title={`weight ${h.score}`}>{h.tag}</span>)}</p>
                                </section>}
                            </>
                        ) : <p className="text-sm text-slate-500">{d.keywords ? "Not fetched yet: press Refresh." : "Add niche keywords to start."}</p>}
                    </div>
                ))}
            </div>
        </div>
    );
}
