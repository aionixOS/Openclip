"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Pencil, Plus, Radio, Trash2, X } from "lucide-react";
import {
    Channel, ChannelInput, Destination, Route, listChannels, createChannel, updateChannel,
    listDestinations, createDestination, deleteDestination, updateDestination, listRoutes, setRoutes, STATUS_META, RouteFilters,
    StrategyInfo, PublisherStatus, listStrategies, getPublisherStatus, connectUrl, disconnectDestination, logoUrl, fetchLogo, uploadLogo, connectInstagram, disconnectInstagram, setRights, UsageRights, CampaignInput, CampaignTerms, CampaignPlatform,
} from "@/lib/library";
import { getCaptionStyles } from "@/lib/api";
import { setDestinationOriginals } from "@/lib/originals";
import { CaptionStyle } from "@/lib/types";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card } from "@/components/library/ui";

const EMPTY: ChannelInput = {
    name: "", youtube_url: "", title_filter: "", active: true, record_live: false, live_minutes: 20,
    max_videos_per_run: 2, clips_per_video: 5, caption_style: "viral_word", output_dir: "", notes: "", copy_style: "",
    exclude_filter: "\\btrailer\\b|\\bteaser\\b",
};

// The logo the edit pass burns onto "Needs edit" petals. With none yet, a connected channel's own picture is pulled once.
function DestLogo({ d, connected, onError }: { d: Destination; connected: boolean; onError: (m: string) => void }) {
    const [has, setHas] = useState(true);
    const [ver, setVer] = useState(0); // a new URL after each change, so the image reloads
    const tried = useRef(false);
    const done = () => { setHas(true); setVer((v) => v + 1); };
    const pull = async (auto = false) => {
        try { await fetchLogo(d.id); done(); } catch (e) { if (!auto) onError((e as Error).message); }
    };
    const missing = () => {
        setHas(false);
        if (connected && !tried.current) { tried.current = true; pull(true); }
    };
    const upload = async (f?: File) => {
        if (f) try { await uploadLogo(d.id, f); done(); } catch (e) { onError((e as Error).message); }
    };
    return (
        <div className="flex items-center gap-2">
            {has
                ? <img src={`${logoUrl(d.id)}?v=${ver}`} onError={missing} alt={`${d.name} logo`} className="h-9 w-9 flex-none rounded-lg object-cover ring-1 ring-white/10" />
                : <span className="flex h-9 w-9 flex-none items-center justify-center rounded-lg bg-white/5 text-[9px] text-slate-500 ring-1 ring-white/10">no logo</span>}
            <span className="flex flex-col text-[11px] leading-tight">
                {connected && <button type="button" onClick={() => pull()} className="text-left text-slate-400 hover:text-white" title={`Use ${d.name}'s own profile picture`}>Pull</button>}
                <label className="cursor-pointer text-slate-400 hover:text-white" title="Used by the edit pass on Needs edit petals">
                    {has ? "Replace" : "Upload"}
                    <input type="file" accept="image/*" className="sr-only" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
                </label>
            </span>
        </div>
    );
}

function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
    return (
        <button
            type="button"
            role="switch"
            aria-checked={checked}
            aria-label={label}
            onClick={() => onChange(!checked)}
            className={`relative h-6 w-11 flex-none rounded-full transition ${checked ? "bg-primary" : "bg-white/15"}`}
        >
            <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${checked ? "left-[22px]" : "left-0.5"}`} />
        </button>
    );
}

const RIGHTS_LABEL: Record<UsageRights, string> = {
    none: "No documented rights", permission: "Permission granted", licensed: "Licensed", own: "Our own content",
    campaign: "Campaign (scoped)", cc_by: "Creative Commons BY (checked per flower)",
};
const PLATFORMS: [CampaignPlatform, string][] = [["youtube", "YouTube Shorts"], ["tiktok", "TikTok"], ["instagram", "Instagram Reels"], ["x", "X"]];
const NO_CAMPAIGN: CampaignInput = { name: "", url: "", joined: true, scope: "", scope_pattern: "", platforms: [], streams_only: true, rules: "", rules_checked: false, screenshot: "" };

const readImage = (file: File) => new Promise<string>((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result));
    r.onerror = () => fail(r.error);
    r.readAsDataURL(file);
});

// Only a person records these (the backend accepts them from the signed-in UI alone). Credit is not permission:
// without a status other than "none" plus evidence, clips of this creator can't be approved, scheduled or uploaded.
// A campaign covers only source videos whose title matches its scope, and only while joined with its rules checked.
function RightsEditor({ c, onSaved }: { c: Channel; onSaved: () => void }) {
    const terms: CampaignTerms | null = c.usage_rights_terms ? JSON.parse(c.usage_rights_terms) : null;
    const [open, setOpen] = useState(false);
    const [rights, setR] = useState<UsageRights>(c.usage_rights);
    const [evidence, setE] = useState(c.usage_rights_evidence);
    const [camp, setCamp] = useState<CampaignInput>(terms ? { ...NO_CAMPAIGN, ...terms, screenshot: "" } : NO_CAMPAIGN);
    const [err, setErr] = useState("");
    const active = c.usage_rights !== "campaign" || (!!terms?.joined && !!terms?.rules_checked);
    const ok = c.usage_rights !== "none" && !!c.usage_rights_evidence && active;
    const setC = <K extends keyof CampaignInput>(k: K, v: CampaignInput[K]) => setCamp((s) => ({ ...s, [k]: v }));
    const save = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            await setRights(c.id, rights, rights === "campaign" ? "" : evidence, rights === "campaign" ? camp : undefined);
            setOpen(false); setErr(""); onSaved();
        } catch (x) { setErr((x as Error).message); }
    };
    return (
        <div className="text-xs">
            <div className="flex items-center gap-2">
                <span className={ok ? "text-emerald-300" : "text-amber-300"}>● {RIGHTS_LABEL[c.usage_rights]}</span>
                {c.usage_rights === "campaign" && terms
                    ? <span className="truncate text-slate-400" title={`${terms.url} · ${terms.screenshot.path}`}>{terms.name}: {terms.scope}{active ? "" : " (inactive)"}</span>
                    : ok && <span className="truncate text-slate-500" title={c.usage_rights_evidence}>{c.usage_rights_evidence}</span>}
                <button type="button" onClick={() => setOpen(!open)} className="ml-auto text-slate-400 hover:text-white">{open ? "Cancel" : "Record rights"}</button>
            </div>
            {!ok && <p className="mt-1 text-slate-500">Petals of this creator can&apos;t be approved or published until usage rights are recorded.</p>}
            {c.usage_rights === "campaign" && terms && (
                <p className="mt-1 text-slate-500">Only petals from flowers matching this campaign&apos;s scope are covered; uploads carry {"\u201c"}#Ad{"\u201d"} at the start, in the description and YouTube&apos;s paid-promotion flag. Submit each link to the campaign within 30 minutes of it going public.</p>
            )}
            {open && (
                <form onSubmit={save} className="mt-2 flex flex-col gap-2">
                    <select value={rights} onChange={(e) => setR(e.target.value as UsageRights)} className={inputCls} aria-label={`Usage rights for ${c.name}`}>
                        {(Object.keys(RIGHTS_LABEL) as UsageRights[]).map((k) => <option key={k} value={k} className="bg-slate-900">{RIGHTS_LABEL[k]}</option>)}
                    </select>
                    {rights === "campaign" ? (
                        <>
                            <input value={camp.name} onChange={(e) => setC("name", e.target.value)} placeholder="Campaign name" className={inputCls} aria-label="Campaign name" />
                            <input value={camp.url} onChange={(e) => setC("url", e.target.value)} placeholder="Campaign URL (https://…)" className={inputCls} aria-label="Campaign URL" />
                            <input value={camp.scope} onChange={(e) => setC("scope", e.target.value)} placeholder="What it covers, e.g. Kai Cenat's GTA 6 streams" className={inputCls} aria-label="Campaign scope" />
                            <input value={camp.scope_pattern} onChange={(e) => setC("scope_pattern", e.target.value)} placeholder="Source-title pattern (regex), e.g. \bgta\s*(6|vi)\b" className={`${inputCls} font-mono`} aria-label="Source title pattern" />
                            <fieldset className="flex flex-wrap gap-3 text-slate-300">
                                <legend className="sr-only">Platforms the campaign allows</legend>
                                {PLATFORMS.map(([k, label]) => (
                                    <label key={k} className="flex items-center gap-1.5">
                                        <input type="checkbox" checked={camp.platforms.includes(k)}
                                            onChange={(e) => setC("platforms", e.target.checked ? [...camp.platforms, k] : camp.platforms.filter((p) => p !== k))} />
                                        {label}
                                    </label>
                                ))}
                            </fieldset>
                            <label className="flex items-center gap-1.5 text-slate-300">
                                <input type="checkbox" checked={camp.streams_only} onChange={(e) => setC("streams_only", e.target.checked)} />
                                Streams only (live captures and stream VODs, not edited uploads)
                            </label>
                            <textarea value={camp.rules} onChange={(e) => setC("rules", e.target.value)} rows={4} placeholder="The campaign's rules as shown after joining (paste them)" className={inputCls} aria-label="Campaign rules" />
                            <label className="flex flex-col gap-1 text-slate-400">
                                Screenshot proving you joined{terms?.screenshot ? ` (on file: ${terms.screenshot.path}; choose a file to replace it)` : " (required)"}
                                <input type="file" accept="image/png,image/jpeg,image/webp" className="text-slate-300"
                                    onChange={async (e) => { const f = e.target.files?.[0]; setC("screenshot", f ? await readImage(f) : ""); }} />
                            </label>
                            <label className="flex items-center gap-1.5 text-slate-300">
                                <input type="checkbox" checked={camp.joined} onChange={(e) => setC("joined", e.target.checked)} />
                                Joined and still running (untick when you leave or the campaign ends)
                            </label>
                            <label className="flex items-center gap-1.5 text-slate-300">
                                <input type="checkbox" checked={camp.rules_checked} onChange={(e) => setC("rules_checked", e.target.checked)} />
                                I&apos;ve read the full rules and the reference files, and these petals can meet them
                            </label>
                        </>
                    ) : (
                        <input value={evidence} onChange={(e) => setE(e.target.value)} placeholder="Link or note naming the document (required)" className={inputCls} aria-label={`Evidence of rights for ${c.name}`} />
                    )}
                    {err && <span className="text-rose-300">{err}</span>}
                    <button type="submit" className={`${btnGhost} !py-1.5 text-xs`}>Save</button>
                </form>
            )}
        </div>
    );
}

function ChannelForm({ initial, captionStyles, destinations, routes, onCancel, onSaved }: {
    initial: Channel | null; captionStyles: CaptionStyle[]; destinations: Destination[]; routes: Route[]; onCancel: () => void; onSaved: () => void;
}) {
    const [f, setF] = useState<ChannelInput>(initial ? { ...initial } : EMPTY);
    const mine = routes.filter((r) => r.channel_id === initial?.id);
    const [targets, setTargets] = useState<Set<string>>(new Set(mine.map((r) => r.destination_id)));
    // per-route title filters; include null = use the channel's title filter above
    const [filters, setFilters] = useState<RouteFilters>(Object.fromEntries(mine.map((r) => [r.destination_id, { include: r.include_filter, exclude: r.exclude_filter }])));
    const setFilter = (id: string, k: "include" | "exclude", v: string) =>
        setFilters((f) => ({ ...f, [id]: { include: f[id]?.include ?? null, exclude: f[id]?.exclude ?? "", [k]: k === "include" && v === "" ? null : v } }));
    const [saving, setSaving] = useState(false);
    const [err, setErr] = useState("");
    const set = <K extends keyof ChannelInput>(k: K, v: ChannelInput[K]) => setF((s) => ({ ...s, [k]: v }));

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        setErr("");
        try {
            const ch = initial ? await updateChannel(initial.id, f) : await createChannel(f);
            await setRoutes(ch.id, [...targets], filters);
            onSaved();
        } catch (e) {
            setErr((e as Error).message);
        } finally {
            setSaving(false);
        }
    };

    const num = (k: "live_minutes" | "max_videos_per_run" | "clips_per_video", label: string, hint: string, max: number) => (
        <label className="text-xs text-slate-400">{label}
            <input type="number" min={1} max={max} value={f[k]} onChange={(e) => set(k, Number(e.target.value))} className={`${inputCls} mt-1`} />
            <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>
        </label>
    );

    return (
        <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/70 p-4 backdrop-blur-sm sm:items-center" role="dialog" aria-modal="true">
            <form onSubmit={submit} className="w-full max-w-2xl rounded-3xl bg-[#0b0b12] p-6 ring-1 ring-white/10 animate-[riseIn_.18s_ease-out]">
                <div className="mb-5 flex items-center justify-between">
                    <h2 className="text-lg font-semibold text-white">{initial ? `Edit ${initial.name}` : "Add channel"}</h2>
                    <button type="button" onClick={onCancel} className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white" aria-label="Close"><X className="h-4 w-4" /></button>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                    <label className="text-xs text-slate-400">Name
                        <input required value={f.name} onChange={(e) => set("name", e.target.value)} placeholder="Kai Cenat" className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400">YouTube channel URL
                        <input required value={f.youtube_url} onChange={(e) => set("youtube_url", e.target.value)} placeholder="https://www.youtube.com/@…" className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400 sm:col-span-2">Title filter (regex, case-insensitive)
                        <input value={f.title_filter} onChange={(e) => set("title_filter", e.target.value)} placeholder="gta|grand theft  (empty = every flower)" className={`${inputCls} mt-1 font-mono`} />
                    </label>
                    <label className="text-xs text-slate-400 sm:col-span-2">Exclude filter (regex)
                        <input value={f.exclude_filter} onChange={(e) => set("exclude_filter", e.target.value)} placeholder="trailer|reaction" className={`${inputCls} mt-1 font-mono`} />
                        <span className="mt-1 block text-[11px] text-slate-500">Flowers whose title matches are never cut. Trailers are someone else&apos;s footage and get claimed.</span>
                    </label>
                    <fieldset className="rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08] sm:col-span-2">
                        <legend className="px-1 text-xs text-slate-400">Post petals to</legend>
                        {destinations.length === 0 && <p className="text-xs text-slate-500">Add an upload channel below first.</p>}
                        <div className="flex flex-col gap-2">
                            {destinations.map((d) => (
                                <div key={d.id} className="flex flex-wrap items-center gap-2">
                                    <label className="flex min-w-36 items-center gap-2 text-sm text-slate-200">
                                        <input type="checkbox" checked={targets.has(d.id)} className="accent-violet-500"
                                            onChange={(e) => setTargets((t) => { const n = new Set(t); e.target.checked ? n.add(d.id) : n.delete(d.id); return n; })} />
                                        {d.name}
                                    </label>
                                    {targets.has(d.id) && (
                                        <>
                                            <input value={filters[d.id]?.include ?? ""} onChange={(e) => setFilter(d.id, "include", e.target.value)}
                                                placeholder="only titles matching (default: title filter)" aria-label={`Only titles matching, for ${d.name}`}
                                                className={`${inputCls} !w-auto flex-1 font-mono text-xs`} />
                                            <input value={filters[d.id]?.exclude ?? ""} onChange={(e) => setFilter(d.id, "exclude", e.target.value)}
                                                placeholder="skip titles matching" aria-label={`Skip titles matching, for ${d.name}`}
                                                className={`${inputCls} !w-auto flex-1 font-mono text-xs`} />
                                        </>
                                    )}
                                </div>
                            ))}
                        </div>
                        <span className="mt-2 block text-[11px] text-slate-500">
                            Each channel picks its own moments from this source. Use &quot;.&quot; in &quot;only titles&quot; to take every flower, e.g. Chilled Clips: only <code>.</code>, skip <code>gta|grand theft</code>.
                        </span>
                    </fieldset>
                    {num("max_videos_per_run", "Flowers per night", "Newest uncut flowers taken each run", 50)}
                    {num("clips_per_video", "Petals per flower", "Top-scored moments kept per flower", 20)}
                    <label className="text-xs text-slate-400">Caption style
                        <select value={f.caption_style} onChange={(e) => set("caption_style", e.target.value)} className={`${inputCls} mt-1`}>
                            <option value="none" className="bg-slate-900">No captions</option>
                            {captionStyles.map((s) => <option key={s.key} value={s.key} className="bg-slate-900">{s.name}</option>)}
                        </select>
                    </label>
                    <label className="text-xs text-slate-400">Output folder
                        <input value={f.output_dir} onChange={(e) => set("output_dir", e.target.value)} placeholder="Default: library/<channel>" className={`${inputCls} mt-1 font-mono text-xs`} />
                    </label>
                    <div className="flex items-center justify-between gap-4 rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08] sm:col-span-2">
                        <div>
                            <p className="text-sm font-semibold text-white">Record live streams</p>
                            <p className="text-xs text-slate-500">If the channel is live when production starts, cut petals from its most recent minutes.</p>
                        </div>
                        <Toggle checked={f.record_live} onChange={(v) => set("record_live", v)} label="Record live streams" />
                    </div>
                    {f.record_live && num("live_minutes", "Live minutes to record", "From the live edge backwards", 240)}
                    <div className="flex items-center justify-between gap-4 rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08] sm:col-span-2">
                        <div>
                            <p className="text-sm font-semibold text-white">Active</p>
                            <p className="text-xs text-slate-500">Inactive channels are skipped by nightly production.</p>
                        </div>
                        <Toggle checked={f.active} onChange={(v) => set("active", v)} label="Channel active" />
                    </div>
                    <label className="text-xs text-slate-400 sm:col-span-2">Copy style
                        <textarea value={f.copy_style} onChange={(e) => set("copy_style", e.target.value)} rows={6} placeholder="Guide for titles, hooks, descriptions and hashtags. Empty = Content Garden's default copy." className={`${inputCls} mt-1 font-mono text-xs leading-relaxed`} />
                        <span className="mt-1 block text-[11px] text-slate-500">Used for every new petal from this channel. Petals are written in a fan's voice, never as the streamer.</span>
                    </label>
                    <label className="text-xs text-slate-400 sm:col-span-2">Notes
                        <textarea value={f.notes} onChange={(e) => set("notes", e.target.value)} rows={2} className={`${inputCls} mt-1 resize-none`} />
                    </label>
                </div>
                {err && <p role="alert" className="mt-4 text-sm text-rose-300">{err}</p>}
                <div className="mt-6 flex justify-end gap-2">
                    <button type="button" onClick={onCancel} className={btnGhost}>Cancel</button>
                    <button type="submit" disabled={saving} className={btnPrimary}>{saving ? "Saving…" : initial ? "Save changes" : "Add channel"}</button>
                </div>
            </form>
        </div>
    );
}

export default function ChannelsPage() {
    const [channels, setChannels] = useState<Channel[] | null>(null);
    const [destinations, setDestinations] = useState<Destination[]>([]);
    const [routes, setRoutesState] = useState<Route[]>([]);
    const [strats, setStrats] = useState<StrategyInfo[]>([]);
    const [pub, setPub] = useState<PublisherStatus | null>(null);
    const [notice, setNotice] = useState("");
    const [captionStyles, setCaptionStyles] = useState<CaptionStyle[]>([]);
    const [editing, setEditing] = useState<Channel | null | "new">(null);
    const [error, setError] = useState("");
    const [newDest, setNewDest] = useState<{ name: string; url: string; platform: Destination["platform"] }>({ name: "", url: "", platform: "youtube" });

    const load = useCallback(async () => {
        try {
            const [c, d, r, st, ps] = await Promise.all([listChannels(), listDestinations(), listRoutes(), listStrategies(), getPublisherStatus()]);
            setChannels(c);
            setDestinations(d);
            setRoutesState(r);
            setStrats(st);
            setPub(ps);
            const q = new URLSearchParams(window.location.search); // back from Google's consent screen
            if (q.get("connected")) setNotice("YouTube connected. Approved petals for this channel will now upload on schedule.");
            if (q.get("youtube_error")) setError(`YouTube connection failed: ${q.get("youtube_error")}`);
            if (q.get("youtube_error")) return;
            if (!q.get("youtube_error")) setError("");
        } catch (e) {
            setError(`Couldn't load channels: ${(e as Error).message}`);
        }
    }, []);

    useEffect(() => { load(); getCaptionStyles().then(setCaptionStyles); }, [load]);

    const toggleActive = async (c: Channel) => {
        try {
            await updateChannel(c.id, { ...c, active: !c.active });
            load();
        } catch (e) { setError((e as Error).message); }
    };

    const addDest = async (e: React.FormEvent) => {
        e.preventDefault();
        try {
            await createDestination(newDest.name, newDest.url, undefined, newDest.platform);
            setNewDest({ name: "", url: "", platform: "youtube" });
            load();
        } catch (e) { setError((e as Error).message); }
    };

    // Creative Studio originals: only a person turns these on (the backend accepts them from the signed-in UI alone)
    const saveOriginals = async (d: Destination, allow: boolean, monetised: boolean) => {
        try { await setDestinationOriginals(d.id, allow, monetised); load(); } catch (e) { setError((e as Error).message); }
    };
    const saveDest = async (d: Destination, patch: Partial<Destination>) => {
        if (Object.entries(patch).every(([k, v]) => d[k as keyof Destination] === v)) return;
        try { await updateDestination({ ...d, ...patch }); load(); } catch (e) { setError((e as Error).message); load(); }
    };

    const removeDest = async (d: Destination) => {
        if (!confirm(`Remove upload channel "${d.name}"?`)) return;
        try { await deleteDestination(d.id); load(); } catch (e) { setError((e as Error).message); }
    };

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader
                title="Channels"
                subtitle="Creators whose flowers you cut petals from. Each one has its own folder, settings and history."
                actions={<button onClick={() => setEditing("new")} className={btnPrimary}><Plus className="h-4 w-4" /> Add channel</button>}
            />
            {error && <ErrorBanner message={error} onRetry={load} />}

            <div className="grid gap-4 md:grid-cols-2">
                {channels === null && !error && Array.from({ length: 2 }).map((_, i) => <div key={i} className="h-56 animate-pulse rounded-2xl bg-white/[0.04]" />)}
                {channels?.map((c) => (
                    <div key={c.id} className={`${card} flex flex-col gap-4 p-5 ${c.active ? "" : "opacity-60"}`}>
                        <div className="flex items-start gap-3">
                            <div className="min-w-0 flex-1">
                                <div className="flex items-center gap-2">
                                    <h3 className="truncate text-lg font-semibold text-white">{c.name}</h3>
                                    {c.record_live && <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-bold uppercase text-rose-300"><Radio className="h-3 w-3" />Live {c.live_minutes}m</span>}
                                </div>
                                <a href={c.youtube_url} target="_blank" rel="noreferrer" className="block truncate text-xs text-slate-500 hover:text-slate-300">{c.youtube_url}</a>
                            </div>
                            <Toggle checked={c.active} onChange={() => toggleActive(c)} label={`${c.name} active`} />
                            <button onClick={() => setEditing(c)} className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white" aria-label={`Edit ${c.name}`}><Pencil className="h-4 w-4" /></button>
                        </div>
                        <div className="grid grid-cols-4 gap-2">
                            {(["generated", "ready", "uploaded", "published"] as const).map((s) => (
                                <Link key={s} href={`/library?channel=${c.id}&status=${s}`} className="rounded-xl bg-white/[0.03] px-3 py-2 ring-1 ring-inset ring-white/[0.06] hover:bg-white/[0.06]">
                                    <span className="block text-xl font-bold tabular-nums text-white">{c.counts[s] ?? 0}</span>
                                    <span className="text-[11px] text-slate-400">{STATUS_META[s].label}</span>
                                </Link>
                            ))}
                        </div>
                        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                            <dt className="text-slate-500">Posts to</dt><dd className="truncate text-slate-300">{routes.filter((r) => r.channel_id === c.id).map((r) => destinations.find((d) => d.id === r.destination_id)?.name).join(", ") || "nowhere yet"}</dd>
                            <dt className="text-slate-500">Title filter</dt><dd className="truncate font-mono text-slate-300">{c.title_filter || "any title"}</dd>
                            <dt className="text-slate-500">Per night</dt><dd className="text-slate-300">{c.max_videos_per_run} flowers × {c.clips_per_video} petals</dd>
                            <dt className="text-slate-500">Output folder</dt><dd className="truncate font-mono text-slate-300" title={c.output_dir}>{c.output_dir}</dd>
                        </dl>
                        <RightsEditor key={`${c.id}${c.usage_rights_at}`} c={c} onSaved={load} />
                    </div>
                ))}
            </div>

            <h2 className="mb-1 mt-12 text-lg font-semibold text-white">Upload channels</h2>
            <p className="mb-4 text-sm text-slate-400">Your channels that petals get uploaded to. Each petal tracks its status on each of these separately.</p>
            {notice && <p role="status" className="mb-3 rounded-xl bg-emerald-500/10 px-4 py-2 text-sm text-emerald-200 ring-1 ring-inset ring-emerald-400/20">{notice}</p>}
            {pub && !pub.client_configured && (
                <div className="mb-3 rounded-xl bg-amber-500/10 px-4 py-3 text-sm text-amber-100 ring-1 ring-inset ring-amber-400/20">
                    Auto-upload needs a Google OAuth client. Save it as <code className="font-mono text-xs">secrets/client_secret.json</code>, then press Connect YouTube on each channel.
                    Authorized redirect URI: <code className="font-mono text-xs">{pub.redirect_uri}</code>
                </div>
            )}
            <div className={`${card} divide-y divide-white/[0.06]`}>
                {destinations.map((d) => {
                    const conn = pub?.destinations.find((x) => x.id === d.id);
                    const pn = d.platform === "threads" ? "Threads" : "Instagram"; // Meta platforms share the token flow
                    return (
                    <div key={d.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                        <DestLogo d={d} connected={d.platform === "youtube" ? !!conn?.connected : !!d.ig_username} onError={setError} />
                        <div className="min-w-0">
                            <span className="font-semibold text-white">{d.name}</span>
                            {d.platform !== "youtube"
                                ? (d.ig_username ? <span className="ml-2 text-xs text-emerald-300">● {pn}: @{d.ig_username}</span> : <span className="ml-2 text-xs text-slate-500">○ {pn} not connected</span>)
                                : conn?.connected
                                ? <span className="ml-2 text-xs text-emerald-300">● YouTube: {conn.yt_channel_title ?? "connected"}
                                    {conn.yt_refresh_expires_at && <span className="ml-2 text-amber-300">sign-in expires {conn.yt_refresh_expires_at} (Google app is in Testing: publish it, then reconnect)</span>}</span>
                                : <span className="ml-2 text-xs text-slate-500">○ not connected</span>}
                        </div>
                        <label className="ml-auto flex items-center gap-2 text-xs text-slate-500">Strategy
                            <select value={d.strategy} onChange={(e) => saveDest(d, { strategy: e.target.value })} className={`${inputCls} !w-auto text-xs`} aria-label={`Petal strategy for ${d.name}`}>
                                {strats.map((s) => <option key={s.key} value={s.key} className="bg-slate-900">{s.label}</option>)}
                            </select>
                        </label>
                        <label className="flex items-center gap-2 text-xs text-slate-500">Posts at
                            <input key={d.slots} defaultValue={d.slots} onBlur={(e) => saveDest(d, { slots: e.target.value })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                                className={`${inputCls} !w-32 font-mono text-xs`} aria-label={`Posting times for ${d.name}`} />
                        </label>
                        <input key={d.timezone} defaultValue={d.timezone} onBlur={(e) => saveDest(d, { timezone: e.target.value.trim() })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                            className={`${inputCls} !w-32 font-mono text-xs`} aria-label={`Timezone for ${d.name}`} title="Timezone for posting times" />
                        <span className="flex items-center gap-2 text-xs text-slate-500" title="Creative Studio may deliver finished flowers to this channel; each still needs your approval on the Flowers page">Flowers
                            <Toggle checked={!!d.allow_original} onChange={(v) => saveOriginals(d, v, !!d.monetised)} label={`Accept Creative Studio flowers on ${d.name}`} /></span>
                        <span className="flex items-center gap-2 text-xs text-slate-500" title="A monetised channel refuses flowers that aren't cleared for commercial use">Monetised
                            <Toggle checked={!!d.monetised} onChange={(v) => saveOriginals(d, !!d.allow_original, v)} label={`${d.name} is monetised`} /></span>
                        {d.platform !== "youtube"
                            ? (d.ig_username
                                ? <button onClick={async () => { if (confirm(`Disconnect ${pn} @${d.ig_username} from ${d.name}? Approved posts will wait until you reconnect.`)) { try { await disconnectInstagram(d.id); load(); } catch (e) { setError((e as Error).message); } } }} className={`${btnGhost} !py-1.5 text-xs`}>Disconnect</button>
                                : <form className="flex items-center gap-2" onSubmit={async (e) => {
                                    e.preventDefault();
                                    const f = e.currentTarget, t = (f.elements.namedItem("token") as HTMLInputElement).value, id = (f.elements.namedItem("ig_user_id") as HTMLInputElement | null)?.value.trim();
                                    try { const r = await connectInstagram(d.id, t, id); f.reset(); setNotice(`${pn} @${r.username} connected. Approved posts go out at ${d.name}'s posting times.`); load(); } catch (err) { setError((err as Error).message); }
                                }}>
                                    {d.platform === "threads"
                                        ? <input name="token" type="password" required autoComplete="off" placeholder="Threads access token" className={`${inputCls} !w-48 text-xs`} aria-label={`Threads access token for ${d.name}`} title="A Threads user token with threads_basic and threads_content_publish (Meta App Dashboard > Use cases > Access the Threads API)" />
                                        : <>
                                    <input name="token" type="password" required autoComplete="off" placeholder="Instagram access token" className={`${inputCls} !w-48 text-xs`} aria-label={`Instagram access token for ${d.name}`} title="Meta App Dashboard > Instagram > Generate access tokens > Generate token" />
                                    <input name="ig_user_id" inputMode="numeric" pattern="\d+" autoComplete="off" placeholder="Account ID (Unified login)" className={`${inputCls} !w-44 text-xs`} aria-label={`Instagram account ID for ${d.name}, needed for a Unified login token`} title="The number under the account name in Meta App Dashboard > Instagram > Generate access tokens. Leave empty for an Instagram Login token." />
                                        </>}
                                    <button type="submit" className={`${btnPrimary} !py-1.5 text-xs`}>Connect {pn}</button>
                                </form>)
                            : conn?.connected
                            ? <button onClick={async () => { if (confirm(`Disconnect YouTube for ${d.name}? Scheduled uploads will wait until you reconnect.`)) { await disconnectDestination(d.id); load(); } }} className={`${btnGhost} !py-1.5 text-xs`}>Disconnect</button>
                            : <a href={connectUrl(d.id)} aria-disabled={!pub?.client_configured} className={`${btnPrimary} !py-1.5 text-xs ${pub?.client_configured ? "" : "pointer-events-none opacity-40"}`}>Connect YouTube</a>}
                        <button onClick={() => removeDest(d)} className="rounded-lg p-2 text-slate-500 hover:bg-white/5 hover:text-rose-300" aria-label={`Remove ${d.name}`}><Trash2 className="h-4 w-4" /></button>
                    </div>
                    );
                })}
                <form onSubmit={addDest} className="flex flex-col gap-2 p-4 sm:flex-row">
                    <input required value={newDest.name} onChange={(e) => setNewDest({ ...newDest, name: e.target.value })} placeholder="Channel name" className={inputCls} aria-label="Upload channel name" />
                    <select value={newDest.platform} onChange={(e) => setNewDest({ ...newDest, platform: e.target.value as Destination["platform"] })} className={`${inputCls} sm:!w-36`} aria-label="Platform">
                        <option value="youtube" className="bg-slate-900">YouTube</option>
                        <option value="instagram" className="bg-slate-900">Instagram</option>
                        <option value="threads" className="bg-slate-900">Threads</option>
                    </select>
                    <input value={newDest.url} onChange={(e) => setNewDest({ ...newDest, url: e.target.value })} placeholder={newDest.platform === "instagram" ? "https://www.instagram.com/youraccount (optional)" : newDest.platform === "threads" ? "https://www.threads.net/@youraccount (optional)" : "https://www.youtube.com/@yourchannel (optional)"} className={inputCls} aria-label="Upload channel URL" />
                    <button type="submit" className={`${btnGhost} flex-none`}><Plus className="h-4 w-4" /> Add</button>
                </form>
            </div>

            {editing && (
                <ChannelForm
                    initial={editing === "new" ? null : editing}
                    captionStyles={captionStyles}
                    destinations={destinations}
                    routes={routes}
                    onCancel={() => setEditing(null)}
                    onSaved={() => { setEditing(null); load(); }}
                />
            )}
        </div>
    );
}
