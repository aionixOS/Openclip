"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, Film, Radio, Search, X } from "lucide-react";
import {
    LibraryClip, Channel, Destination, ClipStatus, ReviewStatus, CLIP_STATUSES, STATUS_META,
    listClips, listChannels, listDestinations, bulkStatus, thumbUrl, videoUrl, fmtDuration, fmtDate,
} from "@/lib/library";
import { ClipDrawer } from "@/components/library/ClipDrawer";
import { StatusChip, PageHeader, ErrorBanner, inputCls, fieldCls, btnGhost, btnPrimary } from "@/components/library/ui";

function ClipTile({ clip, selected, onToggle, onOpen }: { clip: LibraryClip; selected: boolean; onToggle: () => void; onOpen: () => void }) {
    const [hover, setHover] = useState(false);
    const [thumbOk, setThumbOk] = useState(true);
    return (
        <div
            className={`group relative flex flex-col overflow-hidden rounded-2xl bg-white/[0.03] ring-1 ring-inset transition-all duration-200 hover:-translate-y-0.5 hover:bg-white/[0.05] ${selected ? "ring-2 ring-primary" : "ring-white/[0.08] hover:ring-white/20"}`}
            onMouseEnter={() => setHover(true)}
            onMouseLeave={() => setHover(false)}
        >
            <button onClick={onOpen} className="relative block aspect-[9/16] w-full overflow-hidden bg-black text-left" aria-label={`Open ${clip.title}`}>
                {thumbOk && clip.thumbnail_path ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={thumbUrl(clip.id)} alt="" loading="lazy" onError={() => setThumbOk(false)} className="h-full w-full object-cover" />
                ) : (
                    <div className="flex h-full items-center justify-center text-slate-600"><Film className="h-8 w-8" /></div>
                )}
                {hover && clip.file_exists && (
                    <video src={videoUrl(clip.id)} muted autoPlay loop playsInline preload="none" className="absolute inset-0 h-full w-full object-cover" />
                )}
                <div className="pointer-events-none absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-black/90 to-transparent" />
                <span className="absolute bottom-2 right-2 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[11px] text-white backdrop-blur">{fmtDuration(clip.duration)}</span>
                {clip.source_kind === "live" && (
                    <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-md bg-rose-600/90 px-1.5 py-0.5 text-[10px] font-bold uppercase text-white"><Radio className="h-3 w-3" /> Live</span>
                )}
                <span className="absolute right-2 top-2"><StatusChip status={clip.status} className="bg-black/60 backdrop-blur" /></span>
            </button>
            <button
                onClick={onToggle}
                aria-pressed={selected}
                aria-label={selected ? "Deselect petal" : "Select petal"}
                className={`absolute left-2 top-2 flex h-6 w-6 items-center justify-center rounded-md ring-1 transition ${selected ? "bg-primary ring-primary opacity-100" : "bg-black/50 ring-white/30 opacity-0 group-hover:opacity-100 focus:opacity-100"}`}
            >
                {selected && <Check className="h-4 w-4 text-white" />}
            </button>
            <button onClick={onOpen} className="flex flex-1 flex-col gap-1 p-3 text-left">
                <span className="line-clamp-2 text-sm font-semibold leading-snug text-white">{clip.title}</span>
                <span className="truncate text-xs text-slate-400">{clip.channel_name ?? "No channel"} · {fmtDate(clip.created_at)} · <span className="font-mono">#{clip.id.slice(0, 8)}</span></span>
                {clip.publications.some((p) => p.status !== "not_uploaded") && (
                    <span className="mt-1 flex flex-wrap gap-1">
                        {clip.publications.filter((p) => p.status !== "not_uploaded").map((p) => (
                            <span key={p.id} className="inline-flex items-center gap-1 rounded bg-white/5 px-1.5 py-0.5 text-[10px] text-slate-300">
                                <span className={`h-1.5 w-1.5 rounded-full ${STATUS_META[p.status].dot}`} />{p.destination_name}
                            </span>
                        ))}
                    </span>
                )}
            </button>
        </div>
    );
}

// Pending / Published / Rejected, as on Originals; the status chips narrow within the chosen tab.
// Uploaded (on YouTube, not public yet) counts as published.
const TABS = {
    pending: { label: "Budding", statuses: ["generated", "ready", "needs_edit", "scheduled", "failed"] as ClipStatus[] },
    published: { label: "In bloom", statuses: ["uploaded", "published"] as ClipStatus[] },
    rejected: { label: "Pruned", statuses: ["rejected"] as ClipStatus[] },
};
type Tab = keyof typeof TABS;

function LibraryInner() {
    const router = useRouter();
    const sp = useSearchParams();
    const filters = {
        q: sp.get("q") ?? "", channel: sp.get("channel") ?? "", destination: sp.get("destination") ?? "",
        date_from: sp.get("from") ?? "", date_to: sp.get("to") ?? "",
    };
    const status = (sp.get("status") ?? "") as ClipStatus | "";
    // links like /library?status=published (dashboard, Channels) carry no tab: open the tab that holds that status
    const tab: Tab = (sp.get("tab") ?? "") in TABS ? (sp.get("tab") as Tab)
        : (Object.keys(TABS) as Tab[]).find((t) => status && TABS[t].statuses.includes(status)) ?? "pending";
    const openId = sp.get("clip");

    const [clips, setClips] = useState<LibraryClip[] | null>(null);
    const [channels, setChannels] = useState<Channel[]>([]);
    const [destinations, setDestinations] = useState<Destination[]>([]);
    const [error, setError] = useState("");
    const [selected, setSelected] = useState<Set<string>>(new Set());
    const [busy, setBusy] = useState(false);
    const [search, setSearch] = useState(filters.q);
    const debounce = useRef<ReturnType<typeof setTimeout> | null>(null);

    const setParam = useCallback((patch: Record<string, string>) => {
        const p = new URLSearchParams(sp.toString());
        for (const [k, v] of Object.entries(patch)) v ? p.set(k, v) : p.delete(k);
        router.replace(`/library${p.toString() ? `?${p}` : ""}`, { scroll: false });
    }, [router, sp]);

    const key = JSON.stringify(filters);
    const load = useCallback(async () => {
        setError("");
        try {
            setClips(await listClips(JSON.parse(key)));
        } catch (e) {
            setError(`Couldn't load petals: ${(e as Error).message}. Is the backend running?`);
        }
    }, [key]);

    useEffect(() => { load(); }, [load]);
    useEffect(() => { setSearch(filters.q); }, [filters.q]);
    const loadDestinations = useCallback(() => listDestinations().then(setDestinations).catch(() => {}), []);
    useEffect(() => { listChannels().then(setChannels).catch(() => {}); loadDestinations(); }, [loadDestinations]);

    const counts = useMemo(() => {
        const c: Record<string, number> = {};
        for (const clip of clips ?? []) c[clip.status] = (c[clip.status] ?? 0) + 1;
        return c;
    }, [clips]);
    const visible = useMemo(() => (clips ?? []).filter((c) => TABS[tab].statuses.includes(c.status) && (!status || c.status === status)), [clips, tab, status]);
    const tabCount = (t: Tab) => TABS[t].statuses.reduce((n, s) => n + (counts[s] ?? 0), 0);
    const openIdx = visible.findIndex((c) => c.id === openId);
    const openClip = openIdx >= 0 ? visible[openIdx] : (clips ?? []).find((c) => c.id === openId);

    const replaceClip = (updated: LibraryClip) => setClips((cs) => cs?.map((c) => (c.id === updated.id ? updated : c)) ?? cs);

    const applyBulk = async (s: ReviewStatus) => {
        setBusy(true);
        try {
            const r = await bulkStatus([...selected], s);
            const skipped = Object.entries(r.skipped ?? {});
            setSelected(new Set(skipped.map(([id]) => id))); // leave the refused ones selected
            if (skipped.length) setError(`${skipped.length} petal(s) not approved: ${skipped[0][1].join("; ")}${skipped.length > 1 ? " …" : ""}`);
            await load();
        } catch (e) {
            setError(`Bulk update failed: ${(e as Error).message}`);
        } finally {
            setBusy(false);
        }
    };

    // One person's click approves what the review recommended; bulk-status still runs every approval and rights check.
    const recommended = useMemo(() => (clips ?? []).filter((c) => c.recommended), [clips]);
    const approveRecommended = async () => {
        if (!window.confirm(`Approve ${recommended.length} recommended petal(s)?\n\n${recommended.map((c) => `• ${c.title}`).join("\n")}`)) return;
        setBusy(true);
        try {
            const r = await bulkStatus(recommended.map((c) => c.id), "ready");
            const skipped = Object.entries(r.skipped ?? {});
            if (skipped.length) setError(`${skipped.length} petal(s) not approved: ${skipped[0][1].join("; ")}${skipped.length > 1 ? " …" : ""}`);
            await load();
        } catch (e) {
            setError(`Approval failed: ${(e as Error).message}`);
        } finally {
            setBusy(false);
        }
    };

    const toggle = (id: string) => setSelected((s) => {
        const n = new Set(s);
        n.has(id) ? n.delete(id) : n.add(id);
        return n;
    });

    const anyFilter = Object.values(filters).some(Boolean) || status;

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader
                title="Garden"
                subtitle={clips ? `${clips.length} petal${clips.length === 1 ? "" : "s"}${anyFilter ? " match your filters" : ""}` : "Loading petals…"}
                actions={recommended.length > 0 && (
                    <button disabled={busy} onClick={approveRecommended} className={btnPrimary} title={recommended.map((c) => c.title).join("\n")}>
                        <Check className="h-4 w-4" /> Approve recommended ({recommended.length})
                    </button>
                )}
            />

            {/* Filters */}
            <div className="sticky top-[73px] z-30 -mx-4 mb-6 bg-black/80 px-4 py-3 backdrop-blur-xl sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
                <div className="flex flex-wrap items-center gap-2">
                    <div className="relative min-w-[220px] flex-1">
                        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                        <input
                            value={search}
                            onChange={(e) => {
                                setSearch(e.target.value);
                                if (debounce.current) clearTimeout(debounce.current);
                                const v = e.target.value;
                                debounce.current = setTimeout(() => setParam({ q: v.trim() }), 250);
                            }}
                            placeholder="Search titles, descriptions, hashtags…"
                            className={`${inputCls} pl-9`}
                            aria-label="Search petals"
                        />
                    </div>
                    <select value={filters.channel} onChange={(e) => setParam({ channel: e.target.value })} className={fieldCls} aria-label="Filter by channel">
                        <option value="" className="bg-slate-900">All channels</option>
                        {channels.map((c) => <option key={c.id} value={c.id} className="bg-slate-900">{c.name}</option>)}
                    </select>
                    <select value={filters.destination} onChange={(e) => setParam({ destination: e.target.value })} className={fieldCls} aria-label="Filter by upload channel">
                        <option value="" className="bg-slate-900">Any upload channel</option>
                        {destinations.map((d) => <option key={d.id} value={d.id} className="bg-slate-900">Uploaded to {d.name}</option>)}
                    </select>
                    <input type="date" value={filters.date_from} onChange={(e) => setParam({ from: e.target.value })} className={fieldCls} aria-label="Generated from" />
                    <input type="date" value={filters.date_to} onChange={(e) => setParam({ to: e.target.value })} className={fieldCls} aria-label="Generated until" />
                    {anyFilter && (
                        <button onClick={() => { setSearch(""); router.replace(tab === "pending" ? "/library" : `/library?tab=${tab}`, { scroll: false }); }} className={`${btnGhost} !px-3`}>
                            <X className="h-4 w-4" /> Clear
                        </button>
                    )}
                </div>
                <div className="mt-3 flex gap-2" role="tablist" aria-label="Pending, published or rejected">
                    {(Object.keys(TABS) as Tab[]).map((t) => (
                        <button key={t} role="tab" aria-selected={tab === t} onClick={() => setParam({ tab: t === "pending" ? "" : t, status: "" })}
                            className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${tab === t ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5"}`}>
                            {TABS[t].label} <span className="text-slate-500">{tabCount(t)}</span>
                        </button>
                    ))}
                </div>
                <div className="mt-3 flex gap-1.5 overflow-x-auto pb-1" role="tablist" aria-label="Filter by status">
                    {(["", ...CLIP_STATUSES.filter((s) => TABS[tab].statuses.includes(s))] as (ClipStatus | "")[]).map((s) => (
                        <button
                            key={s || "all"}
                            role="tab"
                            aria-selected={status === s}
                            onClick={() => setParam({ status: s })}
                            className={`flex-none rounded-full px-3 py-1.5 text-xs font-semibold transition ${status === s ? "bg-white text-black" : "bg-white/5 text-slate-300 hover:bg-white/10"}`}
                        >
                            {s ? STATUS_META[s].label : "All"}
                            <span className={`ml-1.5 ${status === s ? "text-black/50" : "text-slate-500"}`}>{s ? counts[s] ?? 0 : tabCount(tab)}</span>
                        </button>
                    ))}
                </div>
            </div>

            {error && <ErrorBanner message={error} onRetry={load} />}

            {clips === null && !error ? (
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
                    {Array.from({ length: 10 }).map((_, i) => <div key={i} className="aspect-[9/16] animate-pulse rounded-2xl bg-white/[0.04]" />)}
                </div>
            ) : visible.length === 0 && !error ? (
                <div className="flex flex-col items-center justify-center rounded-2xl bg-white/[0.02] py-24 text-center ring-1 ring-inset ring-white/[0.06]">
                    <Film className="mb-3 h-10 w-10 text-slate-600" />
                    <p className="font-semibold text-white">{anyFilter ? "No petals match these filters" : "No petals yet"}</p>
                    <p className="mt-1 text-sm text-slate-400">{anyFilter ? "Try clearing a filter." : "Tonight's production run will fill this up."}</p>
                </div>
            ) : (
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
                    {visible.map((c) => (
                        <ClipTile key={c.id} clip={c} selected={selected.has(c.id)} onToggle={() => toggle(c.id)} onOpen={() => setParam({ clip: c.id })} />
                    ))}
                </div>
            )}

            {/* Bulk bar */}
            {selected.size > 0 && (
                <div className="fixed inset-x-0 bottom-6 z-40 flex justify-center px-4 animate-[riseIn_.18s_ease-out]">
                    <div className="flex flex-wrap items-center gap-2 rounded-2xl bg-[#111118]/95 p-2 pl-4 shadow-2xl ring-1 ring-white/15 backdrop-blur-xl">
                        <span className="mr-2 text-sm font-semibold text-white">{selected.size} selected</span>
                        <button disabled={busy} onClick={() => applyBulk("ready")} className={`${btnGhost} !py-1.5 text-xs`}>Mark ready to publish</button>
                        <button disabled={busy} onClick={() => applyBulk("generated")} className={`${btnGhost} !py-1.5 text-xs`}>Mark generated</button>
                        <button disabled={busy} onClick={() => applyBulk("rejected")} className={`${btnGhost} !py-1.5 text-xs text-rose-300`}>Reject</button>
                        <button onClick={() => setSelected(new Set(visible.map((c) => c.id)))} className="px-2 text-xs text-slate-400 hover:text-white">Select all {visible.length}</button>
                        <button onClick={() => setSelected(new Set())} className="rounded-lg p-1.5 text-slate-400 hover:bg-white/5 hover:text-white" aria-label="Clear selection"><X className="h-4 w-4" /></button>
                    </div>
                </div>
            )}

            {openClip && (
                <ClipDrawer
                    clip={openClip}
                    destinations={destinations}
                    onClose={() => setParam({ clip: "" })}
                    onPrev={openIdx > 0 ? () => setParam({ clip: visible[openIdx - 1].id }) : undefined}
                    onNext={openIdx >= 0 && openIdx < visible.length - 1 ? () => setParam({ clip: visible[openIdx + 1].id }) : undefined}
                    onChanged={replaceClip}
                    onDestinationsChanged={loadDestinations}
                />
            )}
        </div>
    );
}

export default function LibraryPage() {
    return (
        <Suspense fallback={null}>
            <LibraryInner />
        </Suspense>
    );
}
