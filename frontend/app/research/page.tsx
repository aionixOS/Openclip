"use client";

import { useCallback, useEffect, useState } from "react";
import { ArrowUpRight, ExternalLink, RefreshCw } from "lucide-react";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card, useReelPreview } from "@/components/library/ui";
import { ChannelResearch, ChannelTrends, LaunchItem, ReelItem, ResearchChannel, TrendVideo, getResearch, listResearch, listTrends, queueTrend, refreshTrends, setTrendKeywords } from "@/lib/trends";

const n = (x: number) => (x >= 1e6 ? `${(x / 1e6).toFixed(1)}M` : x >= 1e3 ? `${Math.round(x / 1e3)}K` : String(x));

function Videos({ title, items, metric, onQueue }: { title: string; items: TrendVideo[]; metric: (v: TrendVideo) => string; onQueue: (v: TrendVideo) => void }) {
    const { preview, dialog } = useReelPreview();
    if (!items.length) return null;
    return (
        <section>
            {dialog}
            <h3 className="mb-2 text-sm font-semibold text-white">{title}</h3>
            <ul className="divide-y divide-white/[0.06] text-sm">
                {items.map((v) => (
                    <li key={v.id} className="flex items-center gap-3 py-2">
                        <span className="w-24 flex-none font-mono text-xs text-emerald-300">{metric(v)}</span>
                        <a href={v.url} target="_blank" rel="noreferrer" onClick={preview(v.url)} title="Play it here (Cmd-click opens YouTube)" className="min-w-0 flex-1 truncate text-slate-200 hover:text-white">{v.title}
                            <span className="ml-2 text-xs text-slate-500">{v.channel} · {n(v.views)} views</span><ExternalLink className="ml-1 inline h-3 w-3 text-slate-500" /></a>
                        {v.tracked_channel_id && !v.live_now && <button onClick={() => onQueue(v)} className={`${btnGhost} !py-1 text-xs`}>Cut petals</button>}
                    </li>
                ))}
            </ul>
        </section>
    );
}

// Research, one tab per channel: launches, the weekly Instagram scout's hooks and memes, and YouTube niche trends (backend/research.py, trends.py).
const KEEP = 15; // the scout keeps the newest 15 of each
const UNIT: Record<string, number> = { K: 1e3, M: 1e6 };
// Instagram's display numbers ("3.4M", "85.7K", "8,089") as numbers; null when it didn't show one
const count = (s: string | null) => {
    const m = s?.replace(/,/g, "").match(/^([\d.]+)([KM]?)$/i);
    return m ? parseFloat(m[1]) * (UNIT[m[2].toUpperCase()] ?? 1) : null;
};
type Section = "launch" | "hook" | "meme" | "youtube";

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

// Credibility labels. A lead must never read as verified: only `update.mjs --stage` moves a launch along.
const STAGE = {
    lead: ["Lead · unverified", "Nobody has read the primary source yet. Treat every number in it as a claim.", "bg-amber-500/10 text-amber-200 ring-amber-400/30"],
    source_saved: ["Source saved · claim not checked", "The primary source is saved, but the claim hasn't been checked against it yet.", "bg-sky-500/10 text-sky-200 ring-sky-400/30"],
    claim_checked: ["Claim checked", "The claim was checked against the saved primary source.", "bg-emerald-500/10 text-emerald-200 ring-emerald-400/30"],
} as const;
const SOURCE: Record<string, string> = {
    official: "Official post", paper: "Paper", model: "Model card", demo: "Demo", repo: "Repo", launch: "Show HN launch", news: "News", social: "Social post",
};
const Badge = ({ label, title, cls }: { label: string; title: string; cls: string }) => (
    <span title={title} className={`inline-flex flex-none items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${cls}`}>{label}</span>
);
const sourceBadge = (type: string) => <Badge label={SOURCE[type] ?? "Source type unknown"} title="Where this came from" cls="bg-white/5 text-slate-300 ring-white/10" />;
const igBadge = <Badge label="Instagram sample" title="A format reference, not a claim: numbers are as Instagram showed them that day" cls="bg-white/5 text-slate-300 ring-white/10" />;
const Empty = ({ children }: { children: React.ReactNode }) => <p className="py-8 text-center text-sm text-slate-500">{children}</p>;

function Launches({ items, name }: { items: LaunchItem[]; name: string }) {
    if (!items.length) return <Empty>No launches in {name}&apos;s library right now. The tracker runs every morning at 7:45.</Empty>;
    return (
        <ul className="flex flex-col gap-3">
            {items.map((l) => {
                const [label, why, cls] = STAGE[l.credibility.stage];
                return (
                    <li key={l.id} className="rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]">
                        <div className="flex flex-wrap items-center gap-2">
                            <Badge label={label} title={l.credibility.stage === "lead" ? why : `${why}${l.stage_date ? ` (${l.stage_date})` : ""}${l.stage_note ? `: ${l.stage_note}` : ""}`} cls={cls} />
                            {sourceBadge(l.credibility.source_type)}
                            <span className="text-xs text-slate-500">{l.date ? `published ${l.date} · ` : ""}seen {l.seen}{l.traction ? ` · ${l.traction}` : ""}</span>
                        </div>
                        <a href={l.url} target="_blank" rel="noreferrer" className="group mt-2 inline-flex items-center gap-1 text-base font-semibold text-white hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70">
                            {l.title}<ArrowUpRight aria-hidden className="h-4 w-4 text-slate-500 group-hover:text-slate-300" /><span className="sr-only">(opens {l.source} in a new tab)</span>
                        </a>
                        <p className="mt-1 text-sm text-slate-300">{l.summary}</p>
                        <dl className="mt-3 grid gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[7rem_1fr]">
                            <dt className="text-slate-500">Claim</dt><dd className="text-slate-300">{l.claim}</dd>
                            <dt className="text-slate-500">To confirm it</dt><dd className="text-slate-400">{l.evidence}</dd>
                            <dt className="text-slate-500">Hook</dt><dd className="text-slate-200">{l.hook}</dd>
                        </dl>
                    </li>
                );
            })}
        </ul>
    );
}

// Hooks or memes, most shared first; hooks filter by formula.
function Reels({ kind, items, lib, name }: { kind: "hook" | "meme"; items: ReelItem[]; lib: NonNullable<ChannelResearch["libraries"]["trends"]>; name: string }) {
    const [formula, setFormula] = useState("");
    const { preview, dialog } = useReelPreview();
    const all = [...items].sort((a, b) => (count(b.shares) ?? -1) - (count(a.shares) ?? -1)); // most shared first; "not shown" last
    const formulas = Object.entries(items.reduce<Record<string, number>>((a, h) => ({ ...a, [h.title]: (a[h.title] ?? 0) + 1 }), {})).sort((a, b) => b[1] - a[1]);
    const rows = kind === "hook" && formula ? all.filter((r) => r.title === formula) : all;
    const chip = (on: boolean) => `flex-none rounded-full px-3 py-1.5 text-xs font-semibold transition-colors ${on ? "bg-white text-black" : "bg-white/5 text-slate-300 hover:bg-white/10 active:bg-white/15"}`;

    return (
        <div className="flex flex-col gap-3">
            {kind === "hook" && formulas.length > 1 && (
                <div role="group" aria-label="Filter hooks by formula" className="flex gap-1.5 overflow-x-auto pb-1">
                    <button aria-pressed={!formula} onClick={() => setFormula("")} className={chip(!formula)}>All <span className={!formula ? "text-black/50" : "text-slate-500"}>{items.length}</span></button>
                    {formulas.map(([f, n]) => (
                        <button key={f} aria-pressed={formula === f} onClick={() => setFormula(formula === f ? "" : f)} className={chip(formula === f)}>
                            {f} <span className={formula === f ? "text-black/50" : "text-slate-500"}>{n}</span></button>
                    ))}
                </div>
            )}
            {rows.length ? (
                <ul className="-mx-3 flex flex-col">
                    {rows.map((r) => {
                        const ratio = kind === "meme" && count(r.likes) && count(r.shares) ? count(r.shares)! / count(r.likes)! : null;
                        return (
                            <li key={r.id}>
                                <a href={r.url} target="_blank" rel="noreferrer" onClick={preview(r.url)} title={`Play @${r.creator}'s reel here (Cmd-click opens Instagram)`}
                                    className="group flex items-start gap-4 rounded-xl px-3 py-3 transition-colors hover:bg-white/[0.04] active:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70">
                                    <span className="min-w-0 flex-1">
                                        <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-white">{r.title}{igBadge}</span>
                                        <span className="mt-0.5 block text-sm text-slate-400">{r.summary}</span>
                                        <span className="mt-1 flex items-center gap-1 text-xs text-slate-500 group-hover:text-slate-300">
                                            @{r.creator} · seen {r.seen}
                                            <ArrowUpRight aria-hidden className="h-3 w-3 transition-transform group-hover:-translate-y-px group-hover:translate-x-px motion-reduce:transition-none" />
                                            <span className="sr-only">(plays the reel here)</span>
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
            ) : <Empty>No {kind}s this week. The scout runs every Friday at 7:30 pm.</Empty>}
            {dialog}
            <p className="text-xs text-slate-500">
                {all.length > 0 && all.length < KEEP && `${all.length} of up to ${KEEP}: fewer reels qualified this week. `}
                Shares and likes are as Instagram showed them, among the {lib.last_run.reels_viewed} reels the scout browsed for {name}, not all of Instagram. Texts are paraphrases.
            </p>
        </div>
    );
}

// One upload channel's YouTube niche trends: keywords, refresh, and the lists.
function YouTube({ d, busy, onRefresh, onQueue, onError, reload }: { d: ChannelTrends; busy: boolean; onRefresh: () => void; onQueue: (v: TrendVideo) => void; onError: (m: string) => void; reload: () => void }) {
    return (
        <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-center gap-3">
                <h3 className="text-sm font-semibold text-white">{d.name} <span className="text-xs font-normal text-slate-500">{d.platform}</span></h3>
                <input key={d.keywords} defaultValue={d.keywords} placeholder="niche keywords, e.g. GTA 6, Kai Cenat" aria-label={`Niche keywords for ${d.name}`}
                    onBlur={async (e) => { if (e.target.value !== d.keywords) { try { await setTrendKeywords(d.destination_id, e.target.value); reload(); } catch (err) { onError((err as Error).message); } } }}
                    onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} className={`${inputCls} !w-80 text-sm`} />
                <button onClick={onRefresh} disabled={busy || !d.keywords} className={`${btnPrimary} ml-auto !py-1.5 text-xs disabled:opacity-40`}>
                    <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} /> Refresh</button>
            </div>
            {d.results ? (
                <>
                    <p className="text-xs text-slate-500">Updated {d.results.fetched_at}{d.results.notes.map((x) => <span key={x} className="ml-2 text-amber-300">· {x}</span>)}</p>
                    <Videos title="Live now" items={d.results.live} metric={(v) => `${n(v.viewers)} watching`} onQueue={onQueue} />
                    <Videos title="Taking off (trending, gaming)" items={d.results.taking_off} metric={(v) => `${n(v.views_per_h)}/h`} onQueue={onQueue} />
                    <Videos title="Shorts beating their channel (7 days)" items={d.results.formats} metric={(v) => `${v.outlier}× avg`} onQueue={onQueue} />
                    {!!d.results.hashtags.length && <section>
                        <h3 className="mb-2 text-sm font-semibold text-white">Hashtags on those Shorts</h3>
                        <p className="flex flex-wrap gap-2">{d.results.hashtags.map((h) => <span key={h.tag} className="rounded-lg bg-white/[0.05] px-2 py-1 font-mono text-xs text-slate-200" title={`weight ${h.score}`}>{h.tag}</span>)}</p>
                    </section>}
                </>
            ) : <p className="text-sm text-slate-500">{d.keywords ? "Not fetched yet: press Refresh." : "Add niche keywords to start."}</p>}
        </div>
    );
}

// One channel: Launches, Hooks, Memes and its YouTube niche trends, as sections.
function ChannelPanel({ ch, yt, youtube }: { ch: ResearchChannel; yt: ChannelTrends[]; youtube: (d: ChannelTrends) => React.ReactNode }) {
    const [res, setRes] = useState<ChannelResearch | null>(null);
    const [error, setError] = useState("");
    const has = ch.launches || ch.trends;
    const [section, setSection] = useState<Section>(ch.launches ? "launch" : ch.trends ? "hook" : "youtube");
    const load = useCallback(() => ch.channel ? getResearch(ch.channel).then(setRes, (e) => setError((e as Error).message)) : undefined, [ch.channel]);
    useEffect(() => { if (has) load(); }, [has, load]);

    if (error) return <ErrorRow message={error} onRetry={() => { setError(""); load(); }} />;
    if (has && !res) return <Loading label={`Loading ${ch.name}'s research`} />;
    const items = res?.items ?? [];
    const launches = items.filter((i): i is LaunchItem => i.type === "launch");
    const reels = (t: "hook" | "meme") => items.filter((i): i is ReelItem => i.type === t);
    const trendsLib = res?.libraries.trends;
    const sections: [Section, string, number | null][] = [
        ["launch", "Launches", res?.libraries.launches ? launches.length : null],
        ["hook", trendsLib ? `${trendsLib.labels.hooks} · hooks` : "Hooks", trendsLib ? reels("hook").length : null],
        ["meme", trendsLib ? `${trendsLib.labels.memes} · memes` : "Memes", trendsLib ? reels("meme").length : null],
        ["youtube", "YouTube niche", yt.length || null],
    ];
    const ids = sections.map(([s]) => s);
    const meta = section === "launch" && res?.libraries.launches
        ? `Tracker updated ${res.libraries.launches.updated} · ${res.libraries.launches.last_run.candidates} candidates · keeps the newest ${res.libraries.launches.keep}, up to ${res.libraries.launches.max_age_days} days`
        : (section === "hook" || section === "meme") && trendsLib ? `Scout updated ${trendsLib.updated} · ${trendsLib.last_run.reels_viewed} reels browsed` : "";

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <div role="tablist" aria-label={`${ch.name}: research sections`} className="inline-flex flex-wrap gap-1 rounded-lg bg-white/[0.04] p-1 ring-1 ring-inset ring-white/[0.06]"
                    onKeyDown={arrowKeys(ids, section, setSection, (s) => `res-sec-${s}`)}>
                    {sections.map(([s, label, num]) => (
                        <button key={s} id={`res-sec-${s}`} role="tab" aria-selected={section === s} aria-controls="res-sec-panel" tabIndex={section === s ? 0 : -1} onClick={() => setSection(s)}
                            className={`rounded-md px-3 py-1.5 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${section === s ? "bg-white/10 text-white" : "text-slate-400 hover:text-slate-200 active:bg-white/5"}`}>
                            {label} {num !== null && <span className="font-normal text-slate-500">{num}</span>}
                        </button>
                    ))}
                </div>
                {meta && <span className="text-xs text-slate-500">{meta}</span>}
            </div>
            <div id="res-sec-panel" role="tabpanel" aria-labelledby={`res-sec-${section}`} className="flex flex-col gap-3">
                {section === "launch" && (res?.libraries.launches ? <Launches items={launches} name={ch.name} />
                    : <Empty>No launch library for {ch.name} yet. Launches show up here once a launch tracker runs for this channel.</Empty>)}
                {(section === "hook" || section === "meme") && (trendsLib ? <Reels key={section} kind={section} items={reels(section)} lib={trendsLib} name={ch.name} />
                    : <Empty>No trend library for {ch.name} yet. Hooks and memes show up here after the Instagram scout&apos;s first run for this channel.</Empty>)}
                {section === "youtube" && (yt.length ? <div className="flex flex-col gap-8">{yt.map((d) => <div key={d.destination_id}>{youtube(d)}</div>)}</div>
                    : <Empty>{ch.name} isn&apos;t matched to an upload channel, so it has no YouTube niche trends.</Empty>)}
            </div>
        </div>
    );
}

const tabId = (c: ResearchChannel) => c.channel ?? `dest-${c.destination_ids[0]}`;

export default function ResearchPage() {
    const [channels, setChannels] = useState<ResearchChannel[] | null>(null);
    const [rows, setRows] = useState<ChannelTrends[]>([]);
    const [error, setError] = useState("");
    const [notice, setNotice] = useState("");
    const [busy, setBusy] = useState("");
    const [picked, setPicked] = useState("");
    const load = useCallback(async () => {
        try { const [c, t] = await Promise.all([listResearch(), listTrends()]); setChannels(c); setRows(t); setError(""); } catch (e) { setError((e as Error).message); }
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
    const cur = channels?.find((c) => tabId(c) === picked) ?? channels?.find((c) => c.launches || c.trends) ?? channels?.[0];

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader title="Research" subtitle="Everything gathered for each channel: launches with how far each claim is verified, Instagram hooks and memes as format references, and YouTube niche trends. Read-only here; pipelines read the same index at /api/research." />
            {error && <ErrorBanner message={error} onRetry={load} />}
            {notice && <p role="status" className="mb-3 rounded-xl bg-emerald-500/10 px-4 py-2 text-sm text-emerald-200 ring-1 ring-inset ring-emerald-400/20">{notice}</p>}
            <div className={`${card} flex flex-col gap-4 p-5`}>
                {!channels ? (error ? null : <Loading label="Loading research" />)
                    : !cur ? <Empty>No research yet. Each channel shows up here after its launch tracker or Instagram scout first runs.</Empty>
                    : <>
                        <div role="tablist" aria-label="Channel" className="flex flex-wrap gap-2" onKeyDown={arrowKeys(channels.map(tabId), tabId(cur), setPicked, (s) => `res-ch-${s}`)}>
                            {channels.map((c) => (
                                <button key={tabId(c)} id={`res-ch-${tabId(c)}`} role="tab" aria-selected={cur === c} aria-controls="res-ch-panel" tabIndex={cur === c ? 0 : -1} onClick={() => setPicked(tabId(c))}
                                    className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${cur === c ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 active:bg-white/10"}`}>
                                    {c.name}{!c.launches && !c.trends && <span className="ml-1.5 font-normal text-slate-500">· YouTube only</span>}
                                </button>
                            ))}
                        </div>
                        <div id="res-ch-panel" role="tabpanel" aria-labelledby={`res-ch-${tabId(cur)}`}>
                            <ChannelPanel key={tabId(cur)} ch={cur} yt={rows.filter((d) => cur.destination_ids.includes(d.destination_id))}
                                youtube={(d) => <YouTube d={d} busy={busy === d.destination_id} onRefresh={() => refresh(d.destination_id)} onQueue={queue} onError={setError} reload={load} />} />
                        </div>
                    </>}
            </div>
        </div>
    );
}
