"use client";

import { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, ExternalLink, RefreshCw } from "lucide-react";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card } from "@/components/library/ui";
import { ChannelTrends, LibraryChannel, TrendLibrary, TrendVideo, getTrendLibrary, listTrendLibraries, listTrends, queueTrend, refreshTrends, setTrendKeywords } from "@/lib/trends";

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

// Trend libraries: the weekly Instagram scout's hooks and memes, one per channel (read-only; backend/trends.py).
const KEEP = 15; // the scout keeps the newest 15 of each
const UNIT: Record<string, number> = { K: 1e3, M: 1e6 };
// Instagram's display numbers ("3.4M", "85.7K", "8,089") as numbers; null when it didn't show one
const count = (s: string | null) => {
    const m = s?.replace(/,/g, "").match(/^([\d.]+)([KM]?)$/i);
    return m ? parseFloat(m[1]) * (UNIT[m[2].toUpperCase()] ?? 1) : null;
};
type Kind = "hooks" | "memes";
interface Row { url: string; creator: string; likes: string | null; shares: string | null; lead: string; text: string }

// Left/Right move between a tablist's tabs and focus the new one (only the selected tab is in the Tab order)
function arrowKeys<T extends string>(items: T[], cur: T, set: (t: T) => void, id: (t: T) => string) {
    return (e: React.KeyboardEvent) => {
        const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!step || items.length < 2) return;
        const next = items[(items.indexOf(cur) + step + items.length) % items.length];
        set(next);
        document.getElementById(id(next))?.focus();
    };
}
const ErrorRow = ({ message, onRetry }: { message: string; onRetry: () => void }) => (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl bg-amber-500/10 px-4 py-3 text-sm text-amber-200 ring-1 ring-inset ring-amber-400/20">
        <span className="min-w-0 flex-1">{message}</span>
        <button onClick={onRetry} className={`${btnGhost} !py-1 text-xs`}>Retry</button>
    </div>
);
const Loading = ({ label }: { label: string }) => (
    <ul aria-busy="true" aria-label={label} className="flex flex-col gap-2">
        {[0, 1, 2].map((i) => <li key={i} className="h-16 animate-pulse rounded-xl bg-white/[0.04] motion-reduce:animate-none" />)}
    </ul>
);

// One channel's library: hooks or memes, most shared first; hooks filter by formula.
function ChannelLibrary({ ch }: { ch: LibraryChannel }) {
    const [lib, setLib] = useState<TrendLibrary | null>(null);
    const [error, setError] = useState("");
    const [kind, setKind] = useState<Kind>("hooks");
    const [formula, setFormula] = useState("");
    const load = useCallback(() => getTrendLibrary(ch.channel).then(setLib, (e) => setError((e as Error).message)), [ch.channel]);
    useEffect(() => { if (ch.ready) load(); }, [ch.ready, load]);

    if (!ch.ready) return <p className="py-8 text-center text-sm text-slate-500">No trend library for {ch.name} yet. It shows up here after the scout&apos;s first run for this channel.</p>;
    if (error) return <ErrorRow message={error} onRetry={() => { setError(""); load(); }} />;
    if (!lib) return <Loading label={`Loading ${ch.name}'s trend library`} />;

    const all: Row[] = kind === "hooks"
        ? lib.hooks.map((h) => ({ ...h, lead: h.formula, text: h.opening }))
        : lib.memes.map((m) => ({ ...m, lead: m.format, text: m.why_it_works }));
    all.sort((a, b) => (count(b.shares) ?? -1) - (count(a.shares) ?? -1)); // most shared first; "not shown" last
    const formulas = Object.entries(lib.hooks.reduce<Record<string, number>>((a, h) => ({ ...a, [h.formula]: (a[h.formula] ?? 0) + 1 }), {}))
        .sort((a, b) => b[1] - a[1]);
    const rows = kind === "hooks" && formula ? all.filter((r) => r.lead === formula) : all;
    const kinds: [Kind, string, number][] = [["hooks", lib.labels.hooks, lib.hooks.length], ["memes", lib.labels.memes, lib.memes.length]];
    const chip = (on: boolean) => `flex-none rounded-full px-3 py-1.5 text-xs font-semibold transition-colors ${on ? "bg-white text-black" : "bg-white/5 text-slate-300 hover:bg-white/10 active:bg-white/15"}`;

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <div role="tablist" aria-label={`${ch.name}: hooks or memes`} className="inline-flex gap-1 rounded-lg bg-white/[0.04] p-1 ring-1 ring-inset ring-white/[0.06]"
                    onKeyDown={arrowKeys(kinds.map(([k]) => k), kind, setKind, (k) => `lib-kind-${k}`)}>
                    {kinds.map(([k, label, n]) => (
                        <button key={k} id={`lib-kind-${k}`} role="tab" aria-selected={kind === k} aria-controls="lib-kind-panel" tabIndex={kind === k ? 0 : -1} onClick={() => setKind(k)}
                            className={`rounded-md px-3 py-1.5 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${kind === k ? "bg-white/10 text-white" : "text-slate-400 hover:text-slate-200 active:bg-white/5"}`}>
                            {label} <span className="font-normal text-slate-400">· {k}</span> <span className="text-slate-500">{n}</span>
                        </button>
                    ))}
                </div>
                <span className="text-xs text-slate-500">Scout updated {lib.updated} · {lib.last_run.reels_viewed} reels browsed</span>
            </div>
            <div id="lib-kind-panel" role="tabpanel" aria-labelledby={`lib-kind-${kind}`} className="flex flex-col gap-3">
                {kind === "hooks" && formulas.length > 1 && (
                    <div role="group" aria-label="Filter hooks by formula" className="flex gap-1.5 overflow-x-auto pb-1">
                        <button aria-pressed={!formula} onClick={() => setFormula("")} className={chip(!formula)}>All <span className={!formula ? "text-black/50" : "text-slate-500"}>{lib.hooks.length}</span></button>
                        {formulas.map(([f, n]) => (
                            <button key={f} aria-pressed={formula === f} onClick={() => setFormula(formula === f ? "" : f)} className={chip(formula === f)}>
                                {f} <span className={formula === f ? "text-black/50" : "text-slate-500"}>{n}</span></button>
                        ))}
                    </div>
                )}
                {rows.length ? (
                    <ul className="-mx-3 flex flex-col">
                        {rows.map((r) => {
                            const ratio = kind === "memes" && count(r.likes) && count(r.shares) ? count(r.shares)! / count(r.likes)! : null;
                            return (
                                <li key={r.url}>
                                    <a href={r.url} target="_blank" rel="noreferrer" title={`Open @${r.creator}'s reel on Instagram in a new tab`}
                                        className="group flex items-start gap-4 rounded-xl px-3 py-3 transition-colors hover:bg-white/[0.04] active:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70">
                                        <span className="min-w-0 flex-1">
                                            <span className="block text-sm font-semibold text-white">{r.lead}</span>
                                            <span className="mt-0.5 block text-sm text-slate-400">{r.text}</span>
                                            <span className="mt-1 flex items-center gap-1 text-xs text-slate-500 group-hover:text-slate-300">
                                                @{r.creator} · Instagram
                                                <ArrowUpRight aria-hidden className="h-3 w-3 transition-transform group-hover:-translate-y-px group-hover:translate-x-px motion-reduce:transition-none" />
                                                <span className="sr-only">(opens in a new tab)</span>
                                            </span>
                                        </span>
                                        <span className="w-28 flex-none text-right">
                                            <span className={`block font-mono font-semibold ${r.shares ? "text-base text-white" : "text-xs text-slate-500"}`}>{r.shares ?? "not shown"}</span>
                                            <span className="block text-xs text-slate-500">shares</span>
                                            {ratio !== null && <span title="Shares per like: above 1 means people sent it more than they liked it"
                                                className={`mt-0.5 block text-xs ${ratio >= 1 ? "text-emerald-300" : "text-slate-400"}`}>{ratio.toFixed(ratio < 1 ? 2 : 1)} per like</span>}
                                            <span className="mt-0.5 block text-xs text-slate-500">{r.likes ?? "not shown"} likes</span>
                                        </span>
                                    </a>
                                </li>
                            );
                        })}
                    </ul>
                ) : <p className="py-6 text-center text-sm text-slate-500">No {kind} this week. The scout runs every Friday at 7:30 pm.</p>}
                <p className="text-xs text-slate-500">
                    {all.length > 0 && all.length < KEEP && `${all.length} of up to ${KEEP}: fewer reels qualified this week. `}
                    Shares and likes are as Instagram showed them, among the {lib.last_run.reels_viewed} reels the scout browsed for {ch.name}, not all of Instagram. Texts are paraphrases.
                </p>
            </div>
        </div>
    );
}

// The trend libraries, one tab per channel folder the scout keeps.
function LibraryPanel() {
    const [channels, setChannels] = useState<LibraryChannel[] | null>(null);
    const [error, setError] = useState("");
    const [picked, setPicked] = useState("");
    const load = useCallback(() => listTrendLibraries().then(setChannels, (e) => setError((e as Error).message)), []);
    useEffect(() => { load(); }, [load]);
    const slugs = (channels ?? []).map((c) => c.channel);
    const cur = channels?.find((c) => c.channel === picked) ?? channels?.find((c) => c.ready) ?? channels?.[0];

    return (
        <div className={`${card} flex flex-col gap-4 p-5`}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 className="text-lg font-semibold text-white">Trend library</h2>
                <span className="text-xs text-slate-500">hooks and memes from Instagram, per channel · read-only</span>
            </div>
            {error ? <ErrorRow message={error} onRetry={() => { setError(""); load(); }} />
                : !channels ? <Loading label="Loading trend libraries" />
                : !cur ? <p className="py-8 text-center text-sm text-slate-500">No trend libraries yet. Each channel&apos;s shows up here after the scout&apos;s first run for it.</p>
                : <>
                    <div role="tablist" aria-label="Channel" className="flex flex-wrap gap-2" onKeyDown={arrowKeys(slugs, cur.channel, setPicked, (s) => `lib-ch-${s}`)}>
                        {channels.map((c) => (
                            <button key={c.channel} id={`lib-ch-${c.channel}`} role="tab" aria-selected={cur === c} aria-controls="lib-ch-panel" tabIndex={cur === c ? 0 : -1} onClick={() => setPicked(c.channel)}
                                className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${cur === c ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 active:bg-white/10"}`}>
                                {c.name}{!c.ready && <span className="ml-1.5 font-normal text-slate-500">· not yet</span>}
                            </button>
                        ))}
                    </div>
                    <div id="lib-ch-panel" role="tabpanel" aria-labelledby={`lib-ch-${cur.channel}`}>
                        <ChannelLibrary key={cur.channel} ch={cur} />
                    </div>
                </>}
        </div>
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
                <LibraryPanel />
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
