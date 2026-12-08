"use client";

import { useCallback, useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { ChosenTrack, CopyInput, OriginalPublication, OriginalStatus, Privacy, Track, approveOriginal, editOriginal, listOriginals, rejectOriginal, originalThumbUrl, originalVideoUrl, replaceOriginalThumb, searchAudio, setOriginalAudio } from "@/lib/originals";
import { PageHeader, ErrorBanner, inputCls, btnPrimary, btnGhost, card } from "@/components/library/ui";

const STATUS: Record<OriginalStatus, { label: string; chip: string }> = {
    awaiting_approval: { label: "Awaiting approval", chip: "bg-amber-500/15 text-amber-200 ring-amber-400/30" },
    approved: { label: "Approved", chip: "bg-violet-500/15 text-violet-300 ring-violet-400/30" },
    uploading: { label: "Uploading", chip: "bg-sky-500/15 text-sky-300 ring-sky-400/30" },
    published: { label: "Uploaded", chip: "bg-emerald-500/15 text-emerald-300 ring-emerald-400/30" },
    failed_retryable: { label: "Failed, retrying", chip: "bg-rose-500/15 text-rose-300 ring-rose-400/30" },
    failed_terminal: { label: "Failed: needs you", chip: "bg-rose-500/15 text-rose-300 ring-rose-400/30" },
    rejected: { label: "Rejected", chip: "bg-slate-500/15 text-slate-300 ring-slate-400/30" },
};
const EDITABLE: OriginalStatus[] = ["awaiting_approval", "approved", "failed_retryable", "failed_terminal"];
const REJECTABLE: OriginalStatus[] = ["awaiting_approval", "approved"]; // before the upload starts
// the page's tabs: everything not yet uploaded or rejected is still pending (failures included: they need you)
const TABS = { pending: "Budding", published: "In bloom", rejected: "Pruned" } as const;
type Tab = keyof typeof TABS;
const tabOf = (s: OriginalStatus): Tab => (s === "published" || s === "rejected" ? s : "pending");
const btnReject = "inline-flex items-center justify-center rounded-lg px-4 py-2 text-sm font-semibold text-rose-200 ring-1 ring-inset ring-rose-400/30 bg-rose-500/10 hover:bg-rose-500/20 transition disabled:opacity-40";

// publish_at is UTC ("...Z"); the input shows local time
const toLocal = (iso: string | null) => {
    if (!iso) return "";
    const d = new Date(iso);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocal = (v: string) => (v ? new Date(v).toISOString() : null);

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

function Yes({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
    return <span className={ok ? "text-emerald-300" : "text-rose-300"}>{ok ? yes : no}</span>;
}

const FORMAT = { reel: "Reel", post: "Post", story: "Story", carousel: "Carousel" } as const;

// Instagram Reels only: a track from Instagram's music library, attached by id when it posts. Changing it needs a fresh approval.
function TrackPicker({ p, busy, act }: { p: OriginalPublication; busy: boolean; act: (fn: () => Promise<unknown>) => void }) {
    const [open, setOpen] = useState(false);
    const [q, setQ] = useState("");
    const [tracks, setTracks] = useState<Track[] | null>(null);
    const [err, setErr] = useState("");
    const find = (query: string) => searchAudio(p.destination_id, query).then((t) => { setTracks(t); setErr(""); }, (e: Error) => setErr(e.message));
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
                    <button disabled={busy} onClick={() => { setOpen(!open); if (!tracks) find(""); }} className={btnGhost}>{p.audio ? "Change" : "Add music"}</button>
                    {p.audio && <button disabled={busy} onClick={() => act(() => setOriginalAudio(p.id, null))} className={btnGhost}>Remove</button>}
                </>}
            </div>
            {open && (
                <div className="mt-3 space-y-2">
                    <form onSubmit={(e) => { e.preventDefault(); find(q); }} className="flex gap-2">
                        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search Instagram music (empty = trending)" className={inputCls} />
                        <button className={btnGhost}>Search</button>
                    </form>
                    {err && <p className="text-rose-300">{err}</p>}
                    <ul className="max-h-64 space-y-1 overflow-y-auto">
                        {(tracks ?? []).map((t) => (
                            <li key={t.audio_id} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1 hover:bg-white/5">
                                <span>{t.title}<span className="text-slate-500">{t.artist ? ` · ${t.artist}` : ""}{t.duration_ms ? ` · ${Math.round(t.duration_ms / 1000)} s` : ""}</span></span>
                                <span className="flex gap-2">
                                    {t.link && <a href={t.link} target="_blank" rel="noreferrer" className="text-sky-300 hover:underline">Listen</a>}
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

function OriginalCard({ p, onChanged, onError }: { p: OriginalPublication; onChanged: () => void; onError: (m: string) => void }) {
    const [f, setF] = useState<Form>(toForm(copyOf(p)));
    const [busy, setBusy] = useState(false);
    const [rejecting, setRejecting] = useState(false);
    const [reason, setReason] = useState("");
    const dirty = JSON.stringify(toCopy(f)) !== JSON.stringify(copyOf(p));
    const editable = EDITABLE.includes(p.status);
    const set = <K extends keyof Form>(k: K, v: Form[K]) => setF({ ...f, [k]: v });
    const act = async (fn: () => Promise<unknown>) => {
        setBusy(true);
        try { await fn(); onChanged(); } catch (e) { onError((e as Error).message); } finally { setBusy(false); }
    };
    const r = p.rights;
    const meta = p.platform === "threads" ? "Threads" : "Instagram"; // name for non-YouTube rows
    const portrait = p.file && p.file.height > p.file.width;
    const thumb = `${originalThumbUrl(p.id)}?v=${encodeURIComponent(p.updated_at)}`; // a replaced thumbnail keeps its URL: bust the cache

    return (
        <div className={`${card} grid gap-6 p-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]`}>
            <div className="space-y-3">
                <div className={p.pieces.length > 1 ? "flex snap-x gap-3 overflow-x-auto" : ""}>
                    {p.pieces.map((ext, i) => ext === "jpg"
                        // eslint-disable-next-line @next/next/no-img-element
                        ? <img key={i} src={originalVideoUrl(p.id, i)} alt={`Piece ${i + 1}`} className={`rounded-xl bg-black ${p.pieces.length > 1 ? "w-64 shrink-0 snap-start" : "mx-auto max-h-[70vh] w-auto"}`} />
                        : <video key={i} controls preload="metadata" src={originalVideoUrl(p.id, i)} poster={i === 0 && p.has_thumbnail ? thumb : undefined}
                            className={p.pieces.length > 1 ? "w-64 shrink-0 snap-start rounded-xl bg-black" : `w-full rounded-xl bg-black ${portrait ? "mx-auto max-h-[70vh] aspect-[9/16] w-auto" : "aspect-video"}`} />)}
                </div>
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

            <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2">
                    <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS[p.status].chip}`}>{STATUS[p.status].label}</span>
                    <span className="rounded-full bg-white/5 px-2.5 py-0.5 text-xs text-slate-300 ring-1 ring-inset ring-white/10">{FORMAT[p.format]}{p.pieces.length > 1 ? ` · ${p.pieces.length} pieces` : ""}</span>
                    <span className="text-sm text-white">{p.destination_name ?? "deleted channel"}</span>
                    <span className="text-xs text-slate-500">{p.platform !== "youtube" ? `${meta}: ${p.ig_username ? "@" + p.ig_username : "not connected"}` : `YouTube: ${p.yt_channel_title ?? "not connected"}`}</span>
                    {p.url && <a href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-sky-300 hover:underline">Open <ExternalLink className="h-3 w-3" /></a>}
                </div>
                {p.hook && <p className="text-xs text-slate-500">Hook: {p.hook}</p>}
                {p.error && p.status !== "rejected" && <p className="rounded-lg bg-rose-500/10 px-3 py-2 text-xs text-rose-200">{p.error}</p>}
                {p.format === "story" && <p className="text-xs text-slate-400">A Story has no caption: the caption and hashtags below are not posted, and it disappears after 24 hours.</p>}
                {p.platform === "instagram" && p.format === "reel" && <TrackPicker p={p} busy={busy} act={act} />}
                {p.problems.length > 0 && <ul className="list-disc rounded-lg bg-amber-500/10 py-2 pl-7 pr-3 text-xs text-amber-100">{p.problems.map((x, i) => <li key={i}>{x}</li>)}</ul>}

                <fieldset disabled={!editable || busy} className="space-y-3">
                    <Field label="Title"><input value={f.title} maxLength={100} onChange={(e) => set("title", e.target.value)} className={inputCls} /></Field>
                    <Field label="Description"><textarea value={f.description} rows={5} onChange={(e) => set("description", e.target.value)} className={inputCls} /></Field>
                    <Field label="Caption (other platforms; not sent to YouTube)"><textarea value={f.caption} rows={2} onChange={(e) => set("caption", e.target.value)} className={inputCls} /></Field>
                    <Field label="Hashtags (space-separated)">
                        <input value={f.hashtags} onChange={(e) => set("hashtags", e.target.value)} className={inputCls} />
                    </Field>
                    <Field label="Tags (comma-separated)">
                        <input value={f.tags} onChange={(e) => set("tags", e.target.value)} className={inputCls} />
                    </Field>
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
                    {editable && <button disabled={!dirty || busy} onClick={() => act(() => editOriginal(p.id, toCopy(f)))} className={`${btnGhost} disabled:opacity-40`}>Save changes</button>}
                    {p.status === "awaiting_approval" && (
                        <button disabled={dirty || busy || p.problems.length > 0} onClick={() => act(() => approveOriginal(p.id))} className={`${btnPrimary} disabled:opacity-40`}>
                            Approve to publish ({p.privacy}{p.trial ? ", trial" : ""})
                        </button>
                    )}
                    {dirty && <span className="text-xs text-amber-300">Save first: an edit needs a fresh approval.</span>}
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
                            <button disabled={busy} onClick={() => act(() => rejectOriginal(p.id, reason))} className={btnReject}>Confirm reject</button>
                            <button disabled={busy} onClick={() => { setRejecting(false); setReason(""); }} className={btnGhost}>Cancel</button>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
}

export default function OriginalsPage() {
    const [items, setItems] = useState<OriginalPublication[] | null>(null);
    const [tab, setTab] = useState<Tab>("pending");
    const [channel, setChannel] = useState("");
    const [error, setError] = useState("");
    const load = useCallback(async () => {
        try { setItems(await listOriginals()); setError(""); } catch (e) { setError((e as Error).message); }
    }, []);
    useEffect(() => { listOriginals().then(setItems, (e: Error) => setError(e.message)); }, []);
    const inChannel = (items ?? []).filter((p) => !channel || p.destination_id === channel);
    const shown = inChannel.filter((p) => tabOf(p.status) === tab);
    const channels = [...new Map((items ?? []).map((p) => [p.destination_id, p.destination_name ?? "deleted channel"])).entries()];

    return (
        <main className="mx-auto max-w-7xl px-6 py-10 lg:px-20">
            <PageHeader title="Flowers" subtitle="Finished flowers from Creative Studio. Nothing is uploaded until you approve it here; private is the default."
                actions={<select value={channel} onChange={(e) => setChannel(e.target.value)} className={`${inputCls} !w-56 text-sm`} aria-label="Channel">
                    <option value="" className="bg-slate-900">All channels</option>
                    {channels.map(([id, name]) => <option key={id} value={id} className="bg-slate-900">{name}</option>)}
                </select>} />
            <div role="tablist" className="mb-6 flex gap-2">
                {(Object.keys(TABS) as Tab[]).map((t) => (
                    <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                        className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${tab === t ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5"}`}>
                        {TABS[t]} <span className="text-slate-500">{inChannel.filter((p) => tabOf(p.status) === t).length}</span>
                    </button>
                ))}
            </div>
            {error && <ErrorBanner message={error} onRetry={load} />}
            {items && shown.length === 0 && <p className="text-sm text-slate-500">Nothing {TABS[tab].toLowerCase()}{channel ? " for this channel" : ""}.</p>}
            <div className="space-y-6">
                {shown.map((p) => <OriginalCard key={`${p.id}:${p.updated_at}:${p.status}`} p={p} onChanged={load} onError={setError} />)}
            </div>
        </main>
    );
}
