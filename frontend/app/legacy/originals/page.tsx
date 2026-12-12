"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { ChevronDown, ExternalLink, Flower2, Maximize2, Scissors, Sprout } from "lucide-react";
import { ChosenTrack, CopyInput, OriginalPublication, OriginalStatus, Privacy, Track, approveOriginal, editOriginal, listOriginals, listenUrl, rejectOriginal, originalThumbUrl, originalVideoUrl, replaceOriginalThumb, savedAudio, searchAudio, setOriginalAudio } from "@/lib/originals";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card, Badge, PlatformBadge, Tabs, EmptyState, Loading, useToast, Tone, MediaPreview } from "@/components/library/ui";
import { useUrlState } from "@/lib/useUrlState";

const STATUS: Record<OriginalStatus, { label: string; tone: Tone }> = {
    awaiting_approval: { label: "Awaiting approval", tone: "warning" },
    approved: { label: "Approved", tone: "accent" },
    uploading: { label: "Uploading", tone: "info" },
    published: { label: "Uploaded", tone: "success" },
    failed_retryable: { label: "Failed, retrying", tone: "danger" },
    failed_terminal: { label: "Failed: needs you", tone: "danger" },
    rejected: { label: "Rejected", tone: "neutral" },
    set_aside: { label: "Set aside", tone: "neutral" },
};
const EDITABLE: OriginalStatus[] = ["awaiting_approval", "approved", "failed_retryable", "failed_terminal"];
const REJECTABLE: OriginalStatus[] = ["awaiting_approval", "approved"]; // before the upload starts
// the page's tabs: everything not yet uploaded or rejected is still pending (failures included: they need you)
const TABS = { pending: "Budding", published: "In bloom", rejected: "Pruned" } as const;
type Tab = keyof typeof TABS;
const TAB_IDS = Object.keys(TABS) as Tab[];
const EMPTY: Record<Tab, { icon: typeof Sprout; title: string; text: string }> = {
    pending: { icon: Sprout, title: "Nothing budding", text: "Creative Studio deliveries land here for your approval." },
    published: { icon: Flower2, title: "Nothing in bloom yet", text: "Flowers show here once they're uploaded." },
    rejected: { icon: Scissors, title: "Nothing pruned", text: "Flowers you reject show here. They're never uploaded." },
};
const tabOf = (s: OriginalStatus): Tab => (s === "published" || s === "rejected" ? s : s === "set_aside" ? "rejected" : "pending");
const btnReject = "inline-flex items-center justify-center rounded-lg px-4 py-2 text-sm font-semibold text-rose-200 ring-1 ring-inset ring-rose-400/30 bg-rose-500/10 hover:bg-rose-500/20 transition disabled:opacity-40";

// publish_at is UTC ("...Z"); the input shows local time
const toLocal = (iso: string | null) => {
    if (!iso) return "";
    const d = new Date(iso);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocal = (v: string) => (v ? new Date(v).toISOString() : null);
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "as soon as approved");

function copyOf(p: OriginalPublication): CopyInput {
    return { title: p.title, description: p.description, caption: p.caption, hashtags: p.hashtags, tags: p.tags, privacy: p.privacy, publish_at: p.publish_at, trial: p.trial };
}

// hashtags and tags are edited as text (so spaces and commas can be typed) and parsed for saving and the dirty check
type Form = Omit<CopyInput, "hashtags" | "tags"> & { hashtags: string; tags: string };
const toForm = (c: CopyInput): Form => ({ ...c, hashtags: c.hashtags.join(" "), tags: c.tags.join(", ") });
const toCopy = (f: Form): CopyInput => ({
    ...f, hashtags: f.hashtags.split(/\s+/).filter(Boolean), tags: f.tags.split(",").map((t) => t.trim()).filter(Boolean),
});

function Field({ label, children }: { label: string; children: React.ReactNode }) {
    return <label className="block text-xs font-medium text-slate-400">{label}<div className="mt-1">{children}</div></label>;
}

const Legend = ({ children }: { children: React.ReactNode }) => <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">{children}</legend>;

function Yes({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
    return <span className={ok ? "text-emerald-300" : "text-rose-300"}>{ok ? yes : no}</span>;
}

const FORMAT = { reel: "Reel", post: "Post", story: "Story", carousel: "Carousel" } as const;

// Instagram Reels only: a track from Instagram's music library, attached by id when it posts. Changing it needs a fresh approval.
function TrackPicker({ p, busy, act }: { p: OriginalPublication; busy: boolean; act: (fn: () => Promise<unknown>) => void }) {
    const [open, setOpen] = useState(false);
    const [q, setQ] = useState("");
    const [tracks, setTracks] = useState<Track[] | null>(null);
    const [shown, setShown] = useState(""); // which list is on screen
    const [err, setErr] = useState("");
    const show = (label: string) => (t: Track[]) => { setTracks(t); setShown(label); setErr(""); };
    const fail = (e: Error) => setErr(e.message);
    const find = (query: string) => searchAudio(p.destination_id, query).then(show(query ? `Instagram results for "${query}"` : "Trending on Instagram now"), fail);
    // saved first: no Meta call, and every saved track was offered to this account. None saved yet: ask Meta for trending
    const saved = () => savedAudio(p.destination_id).then((t) => t.length ? show(`Saved for this account (${t.length})`)(t) : find(""), fail);
    const pick = (t: Track) => {
        const chosen: ChosenTrack = { audio_id: t.audio_id, title: t.title, artist: t.artist, audio_volume: 80, video_volume: 50 };
        setOpen(false);
        act(() => setOriginalAudio(p.id, chosen));
    };
    return (
        <div className="rounded-xl bg-white/[0.03] p-3 text-xs text-slate-300 ring-1 ring-inset ring-white/[0.06]">
            <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-white">Music</span>
                <span>{p.audio ? `${p.audio.title}${p.audio.artist ? ` · ${p.audio.artist}` : ""} (music ${p.audio.audio_volume}%, video ${p.audio.video_volume}%)` : "none: the video's own sound"}</span>
                {EDITABLE.includes(p.status) && <>
                    <button disabled={busy} onClick={() => { setOpen(!open); if (!tracks) saved(); }} className={btnGhost}>{p.audio ? "Change" : "Add music"}</button>
                    {p.audio && <button disabled={busy} onClick={() => act(() => setOriginalAudio(p.id, null))} className={btnGhost}>Remove</button>}
                </>}
            </div>
            {open && (
                <div className="mt-3 space-y-2">
                    <form onSubmit={(e) => { e.preventDefault(); find(q); }} className="flex gap-2">
                        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search Instagram music (empty = trending)" className={inputCls} />
                        <button className={btnGhost}>Search</button>
                        <button type="button" onClick={saved} className={btnGhost}>Saved</button>
                    </form>
                    {err && <p className="text-rose-300">{err}</p>}
                    {shown && <p className="text-slate-500">{shown}</p>}
                    <ul className="max-h-64 space-y-1 overflow-y-auto">
                        {(tracks ?? []).map((t) => (
                            <li key={t.audio_id} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1 hover:bg-white/5">
                                <span>{t.title}<span className="text-slate-500">{t.artist ? ` · ${t.artist}` : ""}{t.duration_ms ? ` · ${Math.round(t.duration_ms / 1000)} s` : ""}</span></span>
                                <span className="flex gap-2">
                                    <a href={listenUrl(t)} target="_blank" rel="noreferrer" className="text-sky-300 hover:underline">Listen</a>
                                    <button disabled={busy} onClick={() => pick(t)} className="text-emerald-300 hover:underline">Use</button>
                                </span>
                            </li>
                        ))}
                        {tracks && tracks.length === 0 && <li className="text-slate-500">No tracks found.</li>}
                    </ul>
                </div>
            )}
        </div>
    );
}

function OriginalCard({ p, open, onToggle, onChanged }: { p: OriginalPublication; open: boolean; onToggle: () => void; onChanged: () => void }) {
    const toast = useToast();
    const [f, setF] = useState<Form>(toForm(copyOf(p)));
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [rejecting, setRejecting] = useState(false);
    const [reason, setReason] = useState("");
    const [shown, setShown] = useState<number | null>(null); // the piece open in the full-screen preview
    const dirty = JSON.stringify(toCopy(f)) !== JSON.stringify(copyOf(p));
    const editable = EDITABLE.includes(p.status);
    const set = <K extends keyof Form>(k: K, v: Form[K]) => setF({ ...f, [k]: v });
    // errors stay on the card they belong to; success is a toast, since the card may move to another tab
    const act = async (fn: () => Promise<unknown>, done?: string) => {
        setBusy(true);
        setError("");
        try { await fn(); if (done) toast({ message: done, tone: "success" }); onChanged(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
    };
    const r = p.rights;
    const meta = p.platform === "threads" ? "Threads" : "Instagram"; // name for non-YouTube rows
    const portrait = p.file && p.file.height > p.file.width;
    const thumb = `${originalThumbUrl(p.id)}?v=${encodeURIComponent(p.updated_at)}`; // a replaced thumbnail keeps its URL: bust the cache
    const account = p.platform !== "youtube" ? (p.ig_username ? `@${p.ig_username}` : "not connected") : (p.yt_channel_title ?? "not connected");
    const why = dirty ? "Save your changes first: an edit needs a fresh approval." : p.problems.length ? `Fix ${p.problems.length === 1 ? "the problem" : `the ${p.problems.length} problems`} above first.` : "";
    const body = `flower-${p.id}`;

    return (
        <div className={`${card} overflow-hidden`}>
            <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={body}
                className="flex w-full items-center gap-4 px-5 py-4 text-left transition-colors hover:bg-white/[0.03]">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                {p.has_thumbnail ? <img src={thumb} alt="" className="h-14 w-14 flex-none rounded-lg object-cover ring-1 ring-white/10" />
                    : <span className="grid h-14 w-14 flex-none place-items-center rounded-lg bg-white/5 text-slate-500 ring-1 ring-inset ring-white/10"><Flower2 className="h-5 w-5" aria-hidden /></span>}
                <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-white">{p.title || "Untitled"}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-1.5">
                        <Badge>{FORMAT[p.format]}{p.pieces.length > 1 ? ` · ${p.pieces.length}` : ""}</Badge>
                        <PlatformBadge platform={p.platform} account={p.destination_name ?? "deleted channel"} />
                        <span className="text-xs text-slate-500">{p.status === "published" ? "Uploaded" : `Uploads ${when(p.publish_at)}`}</span>
                    </span>
                </span>
                <Badge tone={STATUS[p.status].tone}>{STATUS[p.status].label}</Badge>
                <ChevronDown aria-hidden className={`h-4 w-4 flex-none text-slate-500 transition-transform motion-reduce:transition-none ${open ? "rotate-180" : ""}`} />
            </button>
            {open && <div id={body} className="grid gap-6 border-t border-white/[0.06] p-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <div className="min-w-0 space-y-3">
                <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>{p.pieces.length > 1 ? `${p.pieces.length} slides` : FORMAT[p.format]}</span>
                    <button type="button" onClick={() => setShown(0)} className={btnGhost}><Maximize2 aria-hidden className="h-3.5 w-3.5" />Preview</button>
                </div>
                {/* every slide visible at once (a sideways strip hid most of them); a click opens that slide full screen */}
                <div className={p.pieces.length > 1 ? "grid grid-cols-3 gap-2" : ""}>
                    {p.pieces.map((ext, i) => p.pieces.length > 1
                        ? <button key={i} type="button" onClick={() => setShown(i)} aria-label={`Open piece ${i + 1} of ${p.pieces.length}`}
                            className="group relative aspect-[4/5] overflow-hidden rounded-lg bg-black ring-1 ring-white/10 hover:ring-white/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
                            {ext === "jpg"
                                // eslint-disable-next-line @next/next/no-img-element
                                ? <img src={originalVideoUrl(p.id, i)} alt="" className="h-full w-full object-cover transition-transform group-hover:scale-[1.03]" />
                                : <video src={originalVideoUrl(p.id, i)} preload="metadata" muted className="h-full w-full object-cover" />}
                            <span className="absolute left-1.5 top-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums text-white">{i + 1}/{p.pieces.length}</span>
                        </button>
                        : ext === "jpg"
                            // eslint-disable-next-line @next/next/no-img-element
                            ? <img key={i} src={originalVideoUrl(p.id, i)} alt="Post" onClick={() => setShown(0)} className="mx-auto max-h-[70vh] w-auto cursor-zoom-in rounded-xl bg-black" />
                            : <video key={i} controls preload="metadata" src={originalVideoUrl(p.id, i)} poster={p.has_thumbnail ? thumb : undefined}
                                className={`w-full rounded-xl bg-black ${portrait ? "mx-auto max-h-[70vh] aspect-[9/16] w-auto" : "aspect-video"}`} />)}
                </div>
                {shown !== null && <MediaPreview label={p.title || "Untitled"} start={shown} onClose={() => setShown(null)}
                    pieces={p.pieces.map((ext, i) => ({ src: originalVideoUrl(p.id, i), video: ext !== "jpg", poster: i === 0 && p.has_thumbnail ? thumb : undefined }))} />}
                {(p.has_thumbnail || (editable && p.platform === "youtube")) && (
                    <div className="text-xs text-slate-400">Thumbnail
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        {p.has_thumbnail && <img src={thumb} alt="Thumbnail" className="mt-1 w-40 rounded-lg ring-1 ring-white/10" />}
                        {/* YouTube only: Instagram Reels get no cover from OpenClip. A new thumbnail needs a fresh approval */}
                        {editable && p.platform === "youtube" && (
                            <label className={`${btnGhost} mt-2 block w-fit cursor-pointer ${busy ? "pointer-events-none opacity-40" : ""}`}>
                                {p.has_thumbnail ? "Replace thumbnail" : "Add thumbnail"} (PNG or JPEG, up to 2 MB)
                                <input type="file" accept="image/png,image/jpeg" className="hidden" onChange={(e) => {
                                    const file = e.target.files?.[0];
                                    e.target.value = "";
                                    if (file) act(() => replaceOriginalThumb(p.id, file));
                                }} />
                            </label>
                        )}
                    </div>
                )}
                <div className="rounded-xl bg-white/[0.03] p-3 text-xs text-slate-300 ring-1 ring-inset ring-white/[0.06]">
                    <div className="mb-2 font-semibold text-white">Rights and compliance</div>
                    <ul className="space-y-1">
                        <li>Publishable: <Yes ok={r.publishable} yes="yes" no="no" /></li>
                        <li>Commercial use: <Yes ok={r.commercial} yes="cleared" no="not cleared" /></li>
                        <li>Synthetic media: {r.syntheticMedia ? "yes (declared to YouTube)" : "no"}</li>
                    </ul>
                    {r.reasons.length > 0 && <ul className="mt-2 list-disc pl-4 text-amber-200">{r.reasons.map((x, i) => <li key={i}>{x}</li>)}</ul>}
                    <table className="mt-2 w-full text-left">
                        <thead className="text-slate-500"><tr><th className="font-normal">Use</th><th className="font-normal">Verdict</th><th className="font-normal">Source</th><th className="font-normal">Rights</th></tr></thead>
                        <tbody>
                            {r.assets.map((a, i) => (
                                <tr key={i}><td>{a.use}</td><td><Yes ok={a.verdict === "permitted"} yes={a.verdict} no={a.verdict} /></td><td>{a.source}</td>
                                    <td>{[a.rights, a.licence, a.holder].filter(Boolean).join(", ") || "—"}</td></tr>
                            ))}
                        </tbody>
                    </table>
                    {r.attribution.length > 0 && (
                        <div className="mt-3">
                            <div className="text-slate-400">Attribution (added to the description, can&apos;t be removed)</div>
                            <ul className="mt-1 space-y-1 font-mono text-[11px] text-slate-200">{r.attribution.map((x, i) => <li key={i}>{x}</li>)}</ul>
                        </div>
                    )}
                </div>
            </div>

            <div className="min-w-0 space-y-4">
                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs text-slate-500">Posts as {account}{p.pieces.length > 1 ? ` · ${p.pieces.length} pieces` : ""}</span>
                    {p.url && <a href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-sky-300 hover:underline">Open <ExternalLink className="h-3 w-3" /></a>}
                </div>
                {p.hook && <p className="text-xs text-slate-500">Hook: {p.hook}</p>}
                {error && <p role="alert" className="rounded-lg bg-rose-500/10 px-3 py-2 text-xs text-rose-200">{error}</p>}
                {p.error && p.status !== "rejected" && <p className="rounded-lg bg-rose-500/10 px-3 py-2 text-xs text-rose-200">{p.error}</p>}
                {p.format === "story" && <p className="text-xs text-slate-400">A Story has no caption: the caption and hashtags below are not posted, and it disappears after 24 hours.</p>}
                {p.platform === "instagram" && p.format === "reel" && <TrackPicker p={p} busy={busy} act={act} />}
                {p.problems.length > 0 && <ul className="list-disc rounded-lg bg-amber-500/10 py-2 pl-7 pr-3 text-xs text-amber-100">{p.problems.map((x, i) => <li key={i}>{x}</li>)}</ul>}

                <fieldset disabled={!editable || busy} className="space-y-3">
                    <Legend>Copy</Legend>
                    <Field label="Title"><input value={f.title} maxLength={100} onChange={(e) => set("title", e.target.value)} className={inputCls} /></Field>
                    <Field label="Description"><textarea value={f.description} rows={5} onChange={(e) => set("description", e.target.value)} className={inputCls} /></Field>
                    <Field label="Caption (other platforms; not sent to YouTube)"><textarea value={f.caption} rows={2} onChange={(e) => set("caption", e.target.value)} className={inputCls} /></Field>
                    <Field label="Hashtags (space-separated)">
                        <input value={f.hashtags} onChange={(e) => set("hashtags", e.target.value)} className={inputCls} />
                    </Field>
                    <Field label="Tags (comma-separated)">
                        <input value={f.tags} onChange={(e) => set("tags", e.target.value)} className={inputCls} />
                    </Field>
                </fieldset>
                <fieldset disabled={!editable || busy}>
                    <Legend>Schedule</Legend>
                    <div className="grid gap-3 sm:grid-cols-2">
                        <Field label="Privacy">
                            <select value={f.privacy} onChange={(e) => set("privacy", e.target.value as Privacy)} className={inputCls}>
                                {(["private", "unlisted", "public"] as Privacy[]).map((v) => <option key={v} value={v} className="bg-slate-900">{v}</option>)}
                            </select>
                        </Field>
                        <Field label="Upload at (empty = as soon as approved)">
                            <input type="datetime-local" value={toLocal(f.publish_at)} onChange={(e) => set("publish_at", fromLocal(e.target.value))} className={inputCls} />
                        </Field>
                    </div>
                    {p.platform === "instagram" && p.format === "reel" && (
                        <label className="flex items-center gap-2 text-xs text-slate-300">
                            <input type="checkbox" checked={f.trial} onChange={(e) => set("trial", e.target.checked)} />
                            Trial Reel: show it to non-followers first; share it to followers from the Instagram app if it does well
                        </label>
                    )}
                </fieldset>

                <details className="text-xs text-slate-400">
                    <summary className="cursor-pointer">{p.platform !== "youtube" ? `Caption as it will be posted to ${meta}` : "Description as it will be sent to YouTube"}</summary>
                    <pre className="mt-2 whitespace-pre-wrap rounded-lg bg-black/30 p-3 font-mono text-[11px] text-slate-200">{p.instagram_caption ?? p.youtube_description}</pre>
                </details>

                <div className="flex flex-wrap items-center gap-3">
                    {editable && <button disabled={!dirty || busy} onClick={() => act(() => editOriginal(p.id, toCopy(f)), "Changes saved.")} className={`${btnGhost} disabled:opacity-40`}>Save changes</button>}
                    {p.status === "awaiting_approval" && (
                        <button disabled={!!why || busy} aria-describedby={why ? `${body}-why` : undefined}
                            onClick={() => act(() => approveOriginal(p.id), `Approved: uploads ${when(p.publish_at)}.`)} className={`${btnPrimary} disabled:opacity-40`}>
                            Approve to publish ({p.privacy}{p.trial ? ", trial" : ""})
                        </button>
                    )}
                    {p.status === "awaiting_approval" && why && <span id={`${body}-why`} className="text-xs text-amber-300">{why}</span>}
                    {REJECTABLE.includes(p.status) && !rejecting && (
                        <button disabled={busy} onClick={() => setRejecting(true)} className={btnReject}>Reject</button>
                    )}
                    {p.approved && <span className="text-xs text-violet-300">Approved by {p.approved_by} at {p.approved_at}</span>}
                    {p.status === "rejected" && (
                        <span className="text-xs text-slate-300">Rejected by {p.rejected_by} at {p.rejected_at}{p.error ? `: ${p.error}` : ""}. It won&apos;t be uploaded.</span>
                    )}
                </div>
                {rejecting && REJECTABLE.includes(p.status) && (
                    <div className="space-y-3 rounded-xl bg-rose-500/[0.06] p-3 ring-1 ring-inset ring-rose-400/20">
                        <p className="text-xs text-rose-100">Reject this flower for {p.destination_name ?? "this channel"}? It will never be uploaded there, and this can&apos;t be undone.</p>
                        <Field label="Reason (optional)">
                            <input value={reason} maxLength={1000} disabled={busy} onChange={(e) => setReason(e.target.value)} className={inputCls} />
                        </Field>
                        <div className="flex gap-3">
                            <button disabled={busy} onClick={() => act(() => rejectOriginal(p.id, reason), "Rejected: it won't be uploaded.")} className={btnReject}>Confirm reject</button>
                            <button disabled={busy} onClick={() => { setRejecting(false); setReason(""); }} className={btnGhost}>Cancel</button>
                        </div>
                    </div>
                )}
            </div>
            </div>}
        </div>
    );
}

function OriginalsPage() {
    const [items, setItems] = useState<OriginalPublication[] | null>(null);
    const [tab, setTab] = useUrlState<Tab>("tab", "pending", TAB_IDS);
    const channels = [...new Map((items ?? []).map((p) => [p.destination_id, p.destination_name ?? "deleted channel"])).entries()];
    const [channel, setChannel] = useUrlState<string>("channel", "", channels.map(([id]) => id));
    const [open, setOpen] = useState<Set<string>>(new Set());
    const [error, setError] = useState("");
    const load = useCallback(async () => {
        try { setItems(await listOriginals()); setError(""); } catch (e) { setError((e as Error).message); }
    }, []);
    useEffect(() => { listOriginals().then(setItems, (e: Error) => setError(e.message)); }, []);
    const inChannel = (items ?? []).filter((p) => !channel || p.destination_id === channel);
    const shown = inChannel.filter((p) => tabOf(p.status) === tab);
    const toggle = (id: string) => setOpen((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n; });
    const empty = EMPTY[tab];

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader title="Flowers" subtitle="Finished flowers from Creative Studio. Nothing is uploaded until you approve it here; private is the default."
                actions={channels.length > 1 && <select value={channel} onChange={(e) => setChannel(e.target.value)} className={`${inputCls} !w-56 text-sm`} aria-label="Channel">
                    <option value="" className="bg-slate-900">All channels</option>
                    {channels.map(([id, name]) => <option key={id} value={id} className="bg-slate-900">{name}</option>)}
                </select>} />
            <Tabs label="Flowers by status" value={tab} onChange={setTab} className="mb-6"
                items={TAB_IDS.map((t) => ({ id: t, label: TABS[t], count: items ? inChannel.filter((p) => tabOf(p.status) === t).length : undefined }))} />
            {error && <ErrorBanner message={error} onRetry={load} />}
            {!items ? !error && <Loading label="Loading flowers" className="h-[5.5rem]" />
                : shown.length === 0 ? <EmptyState icon={empty.icon} title={empty.title}
                    action={channel ? <button onClick={() => setChannel("")} className={btnGhost}>Show all channels</button> : undefined}>
                    {channel ? `Nothing here for this channel. ${empty.text}` : empty.text}</EmptyState>
                : <div className="space-y-3">
                    {/* keyed by the saved copy, not updated_at: a refresh after a status change keeps half-typed edits */}
                    {shown.map((p) => <OriginalCard key={`${p.id}:${JSON.stringify(copyOf(p))}`} p={p} open={open.has(p.id) !== (shown.length === 1)}
                        onToggle={() => toggle(p.id)} onChanged={load} />)}
                </div>}
        </div>
    );
}

// useSearchParams (tab and channel) needs a Suspense boundary for the production build
export default function OriginalsRoute() {
    return <Suspense fallback={null}><OriginalsPage /></Suspense>;
}
