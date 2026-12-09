"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronLeft, ChevronRight, ExternalLink, FolderOpen, Pencil, Plus, RotateCw, X } from "lucide-react";
import {
    LibraryClip, Destination, PublicationStatus, ReviewStatus, PUBLICATION_STATUSES, STATUS_META,
    videoUrl, revealClip, patchClip, markNeedsEdit, getClip, setPublication, createDestination, publishText, fmtDuration, fmtDate, retryPublication,
} from "@/lib/library";
import { CopyButton, StatusChip, inputCls, btnPrimary, btnGhost, useToast } from "./ui";
import { useFocusTrap } from "@/components/ui/useFocusTrap";

interface Props {
    clip: LibraryClip;
    destinations: Destination[];
    onClose: () => void;
    onPrev?: () => void;
    onNext?: () => void;
    onChanged: (c: LibraryClip) => void;
    onDestinationsChanged: () => void;
}

function MetaField({ label, value, hint, mono = false }: { label: string; value: string; hint?: string; mono?: boolean }) {
    return (
        <div className="rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08]">
            <div className="mb-1.5 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}{hint && <span className="ml-1.5 normal-case tracking-normal text-slate-600">· {hint}</span>}</span>
                <CopyButton text={value} label={`Copy ${label.toLowerCase()}`} className="!px-2 !py-1" />
            </div>
            <p className={`whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-100 ${mono ? "font-mono text-[13px]" : ""}`}>{value}</p>
        </div>
    );
}

type EditKey = "title" | "description" | "hashtags" | "keywords";

/** A copyable field that can be edited in place. Lists (hashtags, keywords) edit as space/comma separated text. */
function EditableField({ clip, field, label, onSaved }: { clip: LibraryClip; field: EditKey; label: string; onSaved: (c: LibraryClip) => void }) {
    const sep = field === "hashtags" ? " " : ", ";
    const value = Array.isArray(clip[field]) ? (clip[field] as string[]).join(sep) : (clip[field] as string);
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(value);
    const [err, setErr] = useState("");  // the parent keys this by clip + value, so a new clip or saved value remounts it
    const save = async () => {
        setErr("");
        const v = field === "hashtags" ? draft.split(/[\s,]+/).filter(Boolean).map((h) => (h.startsWith("#") ? h : `#${h}`))
            : field === "keywords" ? draft.split(",").map((k) => k.trim()).filter(Boolean) : draft;
        try { onSaved(await patchClip(clip.id, { [field]: v })); setEditing(false); } catch (e) { setErr((e as Error).message); }
    };
    return (
        <div className="rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08]">
            <div className="mb-1.5 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</span>
                <div className="flex gap-1">
                    {!editing && <button onClick={() => setEditing(true)} className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-white" aria-label={`Edit ${label.toLowerCase()}`}><Pencil className="h-3.5 w-3.5" /></button>}
                    <CopyButton text={value} label={`Copy ${label.toLowerCase()}`} className="!px-2 !py-1" />
                </div>
            </div>
            {editing ? (
                <div className="flex flex-col gap-2">
                    <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={field === "description" ? 4 : 2} className={`${inputCls} resize-y text-sm`} aria-label={label} autoFocus />
                    <div className="flex items-center justify-end gap-2">
                        {err && <span role="alert" className="mr-auto text-xs text-rose-300">{err}</span>}
                        <button onClick={() => { setDraft(value); setEditing(false); }} className={`${btnGhost} !py-1.5 text-xs`}>Cancel</button>
                        <button onClick={save} disabled={draft === value} className={`${btnPrimary} !py-1.5 text-xs`}>Save</button>
                    </div>
                </div>
            ) : (
                <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-100">{value}</p>
            )}
        </div>
    );
}

/** Why the strategy picked this moment and what the editor did to it. */
function WhyPanel({ clip, onChanged }: { clip: LibraryClip; onChanged: (c: LibraryClip) => void }) {
    const toast = useToast();
    const notes = clip.edit_notes ?? {};
    const b = notes.boundaries as number[] | undefined;
    const row = (k: string, v: React.ReactNode) => v ? <><dt className="text-slate-500">{k}</dt><dd className="text-slate-200">{v}</dd></> : null;
    return (
        <section className="rounded-xl bg-white/[0.03] p-3 ring-1 ring-inset ring-white/[0.08]">
            <h2 className="mb-2 text-sm font-semibold text-white">Why this moment</h2>
            {clip.reason && <p className="mb-2 text-sm text-slate-200">{clip.reason}</p>}
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                {row("Strategy", clip.strategy === "chilled" ? "Chilled Clips (moment-first)" : "Streamer petals")}
                {row("Moment", clip.moment_type?.replace(/_/g, " "))}
                {row("Score", clip.moment_score != null ? `${clip.moment_score.toFixed(1)} / 10` : clip.viral_score != null ? `${clip.viral_score} / 10 (model)` : null)}
                {row("Breakdown", Object.keys(clip.scores ?? {}).length ? Object.entries(clip.scores).map(([k, v]) => `${k} ${v}`).join(" · ") : null)}
                {row("Hook", clip.hook ? `${clip.hook}${notes.hook_burned ? " (on screen 0-1.5s)" : " (proposed, not burned in)"}` : null)}
                {row("Cut", b ? `${fmtDuration(b[0])} → ${fmtDuration(b[1])} of the source · ${notes.length_rule ?? ""}` : null)}
                {row("Edit", notes.layout ? [`layout ${notes.layout}`, `captions ${notes.captions}`,
                    (notes.sfx as string[] | undefined)?.length ? `sfx ${(notes.sfx as string[]).map((s) => s.replace(".wav", "")).join(", ")}` : "no sfx",
                    notes.dead_air_removed_s ? `${notes.dead_air_removed_s}s dead air cut` : null].filter(Boolean).join(" · ") : null)}
                {row("Effects", ((notes.effects as { t: number; type: string; name?: string; d?: number }[] | undefined) ?? [])
                    .map((e) => `${e.type === "emoji" ? e.name : e.type === "sfx" ? `${e.name} sound` : e.type === "insert" ? `insert ${e.name}` : e.type === "caption" ? e.name : `${e.type}${e.d ? ` ${e.d}s` : ""}`} at ${e.t.toFixed(1)}s`).join(" · ") || null)}
                {row("Audience", clip.engagement ? `${clip.engagement.ok ? "✓" : "✗"} ${clip.engagement.note}` : "no audience data for this source")}
                {row("Review", clip.review_verdict && `${clip.review_verdict.verdict}${clip.review_verdict.current ? "" : " (petal changed since; review again)"} · ${clip.review_verdict.reasons.join(" · ")} · ${clip.review_verdict.by}`)}
                {row("Quality check", (() => {
                    const q = notes.qa as { ok: boolean; findings: { level: string; message: string }[] } | undefined;
                    if (!q) return null;
                    const shown = q.findings.filter((f) => f.level !== "info");
                    return shown.length ? `${q.ok ? "" : "FAILED · "}${shown.map((f) => f.message).join(" · ")}` : "no issues found";
                })())}
                {row("Audio", clip.audio_note)}
            </dl>
            {clip.warnings?.length > 0 && (
                <div className="mt-3 flex flex-col gap-1.5">
                    {clip.warnings.map((w) => (
                        <p key={w.message} className={`flex items-start gap-1.5 text-xs ${w.level === "high" ? "text-amber-300" : "text-slate-400"}`}>
                            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-none" /> {w.message}
                        </p>
                    ))}
                    <label className="mt-1 flex items-center gap-2 text-xs text-slate-300">
                        <input type="checkbox" checked={clip.risk_ack} className="accent-violet-500"
                            onChange={async (e) => {
                                try { onChanged(await patchClip(clip.id, { risk_ack: e.target.checked })); }
                                catch (x) { toast({ tone: "error", message: `Couldn't save the rights check: ${(x as Error).message}` }); }
                            }} />
                        I&apos;ve checked the rights for this footage
                    </label>
                </div>
            )}
        </section>
    );
}

function PublicationRow({ clip, dest, onSaved }: { clip: LibraryClip; dest: Destination; onSaved: (c: LibraryClip) => void }) {
    const existing = clip.publications.find((p) => p.destination_id === dest.id);
    const initial = {
        status: (existing?.status ?? "not_uploaded") as PublicationStatus,
        upload_date: existing?.upload_date ?? "",
        url: existing?.url ?? "",
        platform_video_id: existing?.platform_video_id ?? "",
        notes: existing?.notes ?? "",
        scheduled_at: existing?.scheduled_at ?? "",
    };
    const [f, setF] = useState(initial);
    const [open, setOpen] = useState(false);
    const [saving, setSaving] = useState(false);
    const [err, setErr] = useState("");
    useEffect(() => setF(initial), [clip.id, existing?.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps
    const dirty = JSON.stringify(f) !== JSON.stringify(initial);

    const save = async (next = f) => {
        setSaving(true);
        setErr("");
        try {
            onSaved(await setPublication(clip.id, dest.id, { ...next, upload_date: next.upload_date || null, scheduled_at: next.scheduled_at || null }));
        } catch (e) {
            setErr((e as Error).message);
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="rounded-xl bg-white/[0.03] ring-1 ring-inset ring-white/[0.08]">
            <div className="flex flex-wrap items-center gap-2 p-3">
                <span className="mr-auto min-w-0 truncate text-sm font-semibold text-white">{dest.name}</span>
                <select
                    aria-label={`Status on ${dest.name}`}
                    value={f.status}
                    onChange={(e) => {
                        const next = { ...f, status: e.target.value as PublicationStatus };
                        setF(next);
                        if (!open) save(next); // quick path: status change saves at once
                    }}
                    className="rounded-lg bg-white/5 px-2 py-1.5 text-xs font-semibold text-slate-100 ring-1 ring-inset ring-white/10 focus:outline-none focus:ring-2 focus:ring-primary/70"
                >
                    {PUBLICATION_STATUSES.map((s) => <option key={s} value={s} className="bg-slate-900">{STATUS_META[s].label}</option>)}
                </select>
                <button onClick={() => setOpen((o) => !o)} className="rounded-lg px-2 py-1.5 text-xs font-medium text-slate-400 hover:bg-white/5 hover:text-white">
                    {open ? "Hide details" : "Details"}
                </button>
            </div>
            {existing?.upload_state === "uploading" && (
                <div className="border-t border-white/[0.06] px-3 py-2">
                    <div className="mb-1 flex justify-between text-xs text-slate-400"><span>Uploading to YouTube…</span><span>{existing.upload_progress}%</span></div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-white/10"><div className="h-full bg-sky-400 transition-all" style={{ width: `${existing.upload_progress}%` }} /></div>
                </div>
            )}
            {!open && (existing?.url || existing?.upload_date || existing?.scheduled_at || existing?.error) && (
                <div className="flex flex-wrap items-center gap-3 border-t border-white/[0.06] px-3 py-2 text-xs text-slate-400">
                    {existing?.scheduled_at && existing.status === "scheduled" && (
                        <span>{existing.platform_video_id ? "On YouTube, goes live" : "Uploads now, goes live"} {fmtDate(existing.scheduled_at)}</span>
                    )}
                    {existing?.error && existing.status !== "published" && (
                        <span className={existing.status === "failed" ? "text-red-300" : "text-amber-300"}>
                            {existing.error}{existing.status === "scheduled" && existing.next_attempt_at ? ` · retrying ${fmtDate(existing.next_attempt_at)}` : ""}
                        </span>
                    )}
                    {existing?.status === "failed" && (
                        <button onClick={async () => { setErr(""); try { onSaved(await retryPublication(clip.id, dest.id)); } catch (e) { setErr((e as Error).message); } }}
                            className="inline-flex items-center gap-1 rounded-lg bg-white/5 px-2 py-1 font-semibold text-slate-100 hover:bg-white/10">
                            <RotateCw className="h-3 w-3" /> Retry
                        </button>
                    )}
                    {existing?.upload_date && <span>Uploaded {existing.upload_date}</span>}
                    {existing?.url && (
                        <a href={existing.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-sky-300 hover:underline">
                            Open video <ExternalLink className="h-3 w-3" />
                        </a>
                    )}
                </div>
            )}
            {open && (
                <div className="grid gap-2 border-t border-white/[0.06] p-3 sm:grid-cols-2">
                    <label className="text-xs text-slate-400 sm:col-span-2">Publish at
                        <input type="datetime-local" value={(f.scheduled_at ?? "").replace(" ", "T")} onChange={(e) => setF({ ...f, scheduled_at: e.target.value.replace("T", " ") })} className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400">Upload date
                        <input type="date" value={f.upload_date ?? ""} onChange={(e) => setF({ ...f, upload_date: e.target.value })} className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400">Platform video ID
                        <input value={f.platform_video_id} onChange={(e) => setF({ ...f, platform_video_id: e.target.value })} placeholder="e.g. dQw4w9WgXcQ" className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400 sm:col-span-2">Published URL
                        <input value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://youtube.com/shorts/…" className={`${inputCls} mt-1`} />
                    </label>
                    <label className="text-xs text-slate-400 sm:col-span-2">Notes
                        <textarea value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} rows={2} className={`${inputCls} mt-1 resize-none`} />
                    </label>
                    <div className="flex items-center justify-end gap-2 sm:col-span-2">
                        {err && <span role="alert" className="mr-auto text-xs text-rose-300">{err}</span>}
                        <button disabled={!dirty || saving} onClick={() => setF(initial)} className={`${btnGhost} !py-1.5 text-xs`}>Reset</button>
                        <button disabled={!dirty || saving} onClick={() => save()} className={`${btnPrimary} !py-1.5 text-xs`}>{saving ? "Saving…" : "Save"}</button>
                    </div>
                </div>
            )}
            {!open && err && <p role="alert" className="px-3 pb-2 text-xs text-rose-300">{err}</p>}
        </div>
    );
}

const FIXES = ["branding", "hook", "originality"] as const;
type EditPass = { running?: boolean; at?: string; hook?: boolean; logo?: string | null; skipped?: string[]; error?: string };

// Approved in principle, but needs our branding, a stronger hook or more originality first: held out of scheduling,
// and the edit pass burns what it can (hook, the upload channel's logo). Approving it again is still a person's click.
function NeedsEdit({ clip, onChanged }: { clip: LibraryClip; onChanged: (c: LibraryClip) => void }) {
    const [fixes, setFixes] = useState<string[]>([...FIXES]);
    const [note, setNote] = useState("");
    const [err, setErr] = useState("");
    const pass = clip.edit_notes?.edit_pass as EditPass | undefined;
    // a pass outlives no backend restart: after 10 minutes "running" means it was cut off
    const [openedAt] = useState(() => Date.now());
    const running = !!pass?.running && openedAt - new Date((pass.at ?? "").replace(" ", "T")).getTime() < 10 * 60_000;
    useEffect(() => {
        if (!running) return;
        const t = setInterval(() => getClip(clip.id).then(onChanged).catch(() => {}), 3000);
        return () => clearInterval(t);
    }, [running, clip.id, onChanged]);
    const mark = async () => {
        setErr("");
        try { onChanged(await markNeedsEdit(clip.id, fixes, note)); setNote(""); } catch (e) { setErr((e as Error).message); }
    };
    const added = [pass?.hook && "hook on screen 0-1.5s", pass?.logo && `logo ${pass.logo}`].filter(Boolean);
    return (
        <div className="mt-3 flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
                {FIXES.map((f) => (
                    <button key={f} aria-pressed={fixes.includes(f)} onClick={() => setFixes((x) => (x.includes(f) ? x.filter((y) => y !== f) : [...x, f]))}
                        className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize transition ${fixes.includes(f) ? "bg-orange-500/20 text-orange-200" : "bg-white/5 text-slate-500"}`}>
                        {f}
                    </button>
                ))}
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Anything else to fix" className={`${inputCls} !py-1 min-w-[140px] flex-1 text-xs`} aria-label="What else needs editing" />
                <button onClick={mark} disabled={running || (!fixes.length && !note.trim())} className={`${btnGhost} !py-1 text-xs text-orange-300`}>
                    <Pencil className="h-3.5 w-3.5" /> Needs edit
                </button>
            </div>
            {pass && (
                <p className="text-xs text-slate-400">
                    Edit pass: {running ? "running…" : pass.running ? "cut off before it finished; mark it again" : pass.error ? `failed: ${pass.error}`
                        : [added.length ? `added ${added.join(", ")}` : "nothing added", ...(pass.skipped ?? [])].join(" · ")}
                    {clip.review_status === "needs_edit" && !running && ". Approve it when it's ready."}
                </p>
            )}
            {err && <p className="text-xs text-rose-300">{err}</p>}
        </div>
    );
}

export function ClipDrawer({ clip, destinations, onClose, onPrev, onNext, onChanged, onDestinationsChanged }: Props) {
    const [revealMsg, setRevealMsg] = useState("");
    const [newDest, setNewDest] = useState("");
    const [err, setErr] = useState("");
    const toast = useToast();
    const panel = useRef<HTMLDivElement>(null);
    useFocusTrap(panel);

    useEffect(() => {
        const onKey = (e: KeyboardEvent) => {
            if ((e.target as HTMLElement)?.closest("input,textarea,select")) return;
            if (e.key === "Escape") onClose();
            if (e.key === "ArrowLeft" && onPrev) onPrev();
            if (e.key === "ArrowRight" && onNext) onNext();
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [onClose, onPrev, onNext]);

    useEffect(() => setRevealMsg(""), [clip.id]);

    const setReview = async (s: ReviewStatus) => {
        setErr("");
        const was = clip.review_status;
        try {
            onChanged(await patchClip(clip.id, { review_status: s }));
            // Rejecting is reversible: it happens at once and offers Undo.
            if (s === "rejected" && was !== "rejected") toast({ message: "Petal pruned.", action: { label: "Undo", onClick: async () => {
                try { onChanged(await patchClip(clip.id, { review_status: was })); } catch (e) { toast({ tone: "error", message: `Couldn't undo: ${(e as Error).message}` }); }
            } } });
        } catch (e) { setErr((e as Error).message); }
    };

    const reveal = async () => {
        try {
            const r = await revealClip(clip.id);
            setRevealMsg(`Opened in Finder: ${r.path}`);
        } catch (e) {
            setRevealMsg((e as Error).message);
        }
    };

    const addDest = async () => {
        if (!newDest.trim()) return;
        setErr("");
        try {
            await createDestination(newDest.trim());
            setNewDest("");
            onDestinationsChanged();
        } catch (e) { setErr((e as Error).message); }
    };

    return (
        <div className="fixed inset-0 z-[60] flex justify-end" role="dialog" aria-modal="true" aria-label={clip.title}>
            <div className="absolute inset-0 bg-black/70 backdrop-blur-sm animate-[fadeIn_.15s_ease-out]" onClick={onClose} />
            <div ref={panel} className="relative flex h-full w-full max-w-5xl flex-col overflow-hidden bg-[#07070c] ring-1 ring-white/10 animate-[slideIn_.2s_cubic-bezier(.2,.8,.2,1)] md:rounded-l-3xl">
                {/* Header */}
                <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-3 sm:px-6">
                    <StatusChip status={clip.status} />
                    <span className="truncate text-xs text-slate-400">
                        {clip.channel_name ?? "No channel"} · {fmtDuration(clip.duration)} · {fmtDate(clip.created_at)}
                    </span>
                    {/* the short id: what Claude Code takes (needs_edit.py), the file name's suffix, and searchable */}
                    <CopyButton text={clip.id.slice(0, 8)} label={`#${clip.id.slice(0, 8)}`} className="!py-1 font-mono text-xs" />
                    <div className="ml-auto flex items-center gap-1">
                        <button disabled={!onPrev} onClick={onPrev} className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white disabled:opacity-30" aria-label="Previous petal (←)"><ChevronLeft className="h-4 w-4" /></button>
                        <button disabled={!onNext} onClick={onNext} className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white disabled:opacity-30" aria-label="Next petal (→)"><ChevronRight className="h-4 w-4" /></button>
                        <button onClick={onClose} className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white" aria-label="Close (Esc)" data-autofocus><X className="h-4 w-4" /></button>
                    </div>
                </div>

                <div className="grid flex-1 gap-6 overflow-y-auto p-4 sm:p-6 md:grid-cols-[minmax(0,320px)_1fr]">
                    {/* Preview */}
                    <div className="flex flex-col gap-3">
                        <div className="overflow-hidden rounded-2xl bg-black ring-1 ring-white/10">
                            {clip.file_exists ? (
                                <video key={clip.id} src={videoUrl(clip.id)} controls autoPlay playsInline className="aspect-[9/16] w-full bg-black object-contain" />
                            ) : (
                                <div className="flex aspect-[9/16] items-center justify-center p-6 text-center text-sm text-rose-300">Petal file is missing on disk</div>
                            )}
                        </div>
                        <button onClick={reveal} disabled={!clip.file_exists} className={`${btnGhost} w-full`}>
                            <FolderOpen className="h-4 w-4" /> Open file location
                        </button>
                        <p className="break-all font-mono text-[11px] leading-snug text-slate-500" title={clip.abs_path ?? ""}>{revealMsg || clip.abs_path}</p>
                        {clip.source_url && (
                            <a href={clip.source_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-white">
                                Source: <span className="truncate">{clip.source_title ?? clip.source_url}</span> <ExternalLink className="h-3 w-3 flex-none" />
                            </a>
                        )}
                    </div>

                    {/* Metadata + publishing */}
                    <div className="flex min-w-0 flex-col gap-5">
                        <section>
                            <div className="mb-3 flex items-center justify-between gap-2">
                                <h2 className="text-sm font-semibold text-white">Publishing details</h2>
                                <CopyButton text={publishText(clip)} label="Copy all" primary />
                            </div>
                            <div className="flex flex-col gap-2.5">
                                <EditableField key={`title-${clip.id}-${clip.updated_at}`} clip={clip} field="title" label="Title" onSaved={onChanged} />
                                {clip.hook && <MetaField label="Hook" hint={clip.edit_notes?.hook_burned ? "burned into the first 1.5s" : "proposed"} value={clip.hook} />}
                                <EditableField key={`description-${clip.id}-${clip.updated_at}`} clip={clip} field="description" label="Description" onSaved={onChanged} />
                                <EditableField key={`hashtags-${clip.id}-${clip.updated_at}`} clip={clip} field="hashtags" label="Hashtags" onSaved={onChanged} />
                                <EditableField key={`keywords-${clip.id}-${clip.updated_at}`} clip={clip} field="keywords" label="Keywords" onSaved={onChanged} />
                            </div>
                        </section>

                        <WhyPanel clip={clip} onChanged={onChanged} />

                        <section>
                            <h2 className="mb-3 text-sm font-semibold text-white">Review</h2>
                            {clip.approval_problems?.length > 0 && clip.review_status !== "ready" && (
                                <ul className="mb-3 flex flex-col gap-1 rounded-xl bg-rose-500/10 p-3 text-xs text-rose-200 ring-1 ring-inset ring-rose-400/20" aria-label="Why this petal can't be approved">
                                    {clip.approval_problems.map((p) => <li key={p} className="flex gap-1.5"><X className="mt-0.5 h-3 w-3 flex-none" />{p}</li>)}
                                </ul>
                            )}
                            {clip.approval_problems?.length === 0 && clip.review_status !== "ready" && (
                                <p className="mb-3 flex items-center gap-1.5 text-xs text-emerald-300"><Check className="h-3.5 w-3.5" /> Passes this channel&apos;s approval rules</p>
                            )}
                            <div className="inline-flex rounded-xl bg-white/[0.04] p-1 ring-1 ring-inset ring-white/10" role="radiogroup" aria-label="Review status">
                                {(["generated", "ready", "rejected"] as ReviewStatus[]).map((s) => (
                                    <button
                                        key={s}
                                        role="radio"
                                        aria-checked={clip.review_status === s}
                                        onClick={() => setReview(s)}
                                        disabled={s === "ready" && clip.review_status !== "ready" && clip.approval_problems?.length > 0}
                                        className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-40 ${clip.review_status === s ? "bg-white/10 text-white shadow" : "text-slate-400 hover:text-white"}`}
                                    >
                                        {STATUS_META[s].label}
                                    </button>
                                ))}
                            </div>
                            {clip.status !== "published" && <NeedsEdit key={clip.id} clip={clip} onChanged={onChanged} />}
                        </section>

                        <section>
                            <h2 className="mb-1 text-sm font-semibold text-white">Uploads</h2>
                            <p className="mb-3 text-xs text-slate-500">One record per channel you upload to. Approving a petal schedules it into each channel&apos;s next free posting time.</p>
                            <div className="flex flex-col gap-2">
                                {destinations.length === 0 && <p className="text-sm text-slate-400">Add the channel you upload to below.</p>}
                                {destinations.map((d) => <PublicationRow key={d.id} clip={clip} dest={d} onSaved={onChanged} />)}
                            </div>
                            <div className="mt-3 flex gap-2">
                                <input
                                    value={newDest}
                                    onChange={(e) => setNewDest(e.target.value)}
                                    onKeyDown={(e) => e.key === "Enter" && addDest()}
                                    placeholder="Add upload channel (e.g. GTA Clips Daily)"
                                    className={inputCls}
                                    aria-label="New upload channel name"
                                />
                                <button onClick={addDest} disabled={!newDest.trim()} className={btnGhost}><Plus className="h-4 w-4" /> Add</button>
                            </div>
                            {err && <p role="alert" className="mt-2 text-xs text-rose-300">{err}</p>}
                        </section>
                    </div>
                </div>
            </div>
        </div>
    );
}
