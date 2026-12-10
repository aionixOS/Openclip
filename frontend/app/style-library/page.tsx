"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowUpRight, Maximize2 } from "lucide-react";
import { PageHeader, ErrorBanner, MediaPreview, btnGhost, btnPrimary, card, embedUrl, inputCls, useReelPreview } from "@/components/library/ui";
import { req } from "@/lib/library";
import { getApiBaseUrl } from "@/lib/api";
import { listenUrl } from "@/lib/originals";

// Library: views of the style libraries (backend/style_library.py); only Music writes, when a person browses an account. The Reel Style Library is read from its folder,
// Creative Studio's templates and styles are asked of its MCP server, and the music is Content Garden's own ig_audio table.

type Metrics = { views: string | null; likes: string | null; comments: string | null; source?: string; note?: string };
interface Benchmark {
    id: string; url: string; creator: string; metrics: Metrics; dateChecked: string; hook?: string; whyEffective?: string;
    weak?: string | null; verified?: boolean; inferred?: string[];
}
interface ReelStyle {
    id: string; name: string; status: "spec-only" | "demo-rendered" | "production-ready"; route: string;
    tags: Record<string, string[] | string>; demo: string | null; demo_served: boolean; markdown: string | null; benchmark_items: Benchmark[];
}
interface ReelLibrary {
    updated: string; styles: ReelStyle[]; proposedStyles: { id: string; evidence: string }[]; captionPresets: { id: string; status: string }[];
    captionPreset: string | null; readme: string | null; roadmap: string | null; benchmarksChecked: string | null;
}
interface PostStyle { id: string; name: string; mood: string[]; topics: string[]; fonts: string[]; ai_art: "none" | "optional"; extends: string | null; samples: number }
interface PostLibrary { readme: string | null; history: Record<string, string[]>; styles: PostStyle[] }
interface CsTemplate { id: string; name: string; description: string; source: string; category: string; version: number; versions: number; aspect: string; durationS: number; shots: number; cameras: string[]; warnings: string[]; demo_served?: boolean }
interface CsGroup { id: string; kind: string; name: string; tags: string[]; builtIn?: boolean; tokens: Record<string, unknown>; notes?: string }
type CsLibraries = { available: false; reason: string } | {
    available: true; templates: { items: CsTemplate[]; problems: string[] }; styles: { groups: CsGroup[]; stacks: { id: string; name: string; groups: string[] }[]; kinds: string[]; problems: string[] };
};
interface Account { id: string; name: string; ig_username: string | null; connected: boolean; unified_login: boolean }
// is_ads_eligible is Meta's flag (ads only): true/false, or null when Meta didn't say (SQLite stores it as 1/0)
interface Track { audio_id: string; title: string; artist: string; duration_ms: number | null; link: string; destination_id: string | null; trending_rank: number | null; last_seen: string; is_ads_eligible: number | null }
type Found = Pick<Track, "audio_id" | "title" | "artist" | "duration_ms" | "link"> & { is_ads_eligible: boolean | null };

const STATUS = {
    "spec-only": ["Spec only", "STYLE.md written; no demo rendered", "bg-white/5 text-slate-300 ring-white/10"],
    "demo-rendered": ["Demo rendered", "A demo rendered, but its QA found a blocking gap", "bg-amber-500/10 text-amber-200 ring-amber-400/30"],
    "production-ready": ["Production ready", "A demo rendered and passed the demo QA", "bg-emerald-500/10 text-emerald-200 ring-emerald-400/30"],
} as const;
const Badge = ({ label, title, cls }: { label: string; title?: string; cls: string }) => (
    <span title={title} className={`inline-flex flex-none items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${cls}`}>{label}</span>
);
const grey = "bg-white/5 text-slate-300 ring-white/10";
const Empty = ({ children }: { children: React.ReactNode }) => <p className="py-8 text-center text-sm text-slate-500">{children}</p>;
const Loading = ({ label }: { label: string }) => (
    <ul aria-busy="true" aria-label={label} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {[0, 1, 2].map((i) => <li key={i} className="h-28 animate-pulse rounded-xl bg-white/[0.04] motion-reduce:animate-none" />)}
    </ul>
);
const shown = (v: string | null) => v ?? "not shown";

// Just enough markdown for the library's own files: headings, lists, tables, code fences, **bold** and `code`.
function Inline({ text }: { text: string }) {
    return <>{text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((p, i) =>
        p.startsWith("**") ? <strong key={i} className="font-semibold text-white">{p.slice(2, -2)}</strong>
            : p.startsWith("`") ? <code key={i} className="rounded bg-white/[0.06] px-1 font-mono text-[0.85em] text-slate-200">{p.slice(1, -1)}</code> : p)}</>;
}
function Markdown({ text }: { text: string }) {
    const out: React.ReactNode[] = [];
    const lines = text.split("\n");
    for (let i = 0; i < lines.length; i++) {
        const l = lines[i];
        if (l.startsWith("```")) {
            const end = lines.indexOf("```", i + 1) === -1 ? lines.length : lines.indexOf("```", i + 1);
            out.push(<pre key={i} className="overflow-x-auto rounded-lg bg-black/30 p-3 font-mono text-xs text-slate-300">{lines.slice(i + 1, end).join("\n")}</pre>);
            i = end;
        } else if (l.startsWith("|")) {
            const rows: string[][] = [];
            for (; i < lines.length && lines[i].startsWith("|"); i++) if (!/^\|[\s|:-]+\|$/.test(lines[i])) rows.push(lines[i].slice(1, -1).split("|").map((c) => c.trim()));
            i--;
            out.push(<div key={i} className="overflow-x-auto"><table className="w-full text-left text-xs"><tbody>{rows.map((r, ri) => (
                <tr key={ri} className="border-b border-white/[0.06] align-top">{r.map((c, ci) => ri === 0
                    ? <th key={ci} className="px-2 py-1.5 font-semibold text-slate-200"><Inline text={c} /></th>
                    : <td key={ci} className="px-2 py-1.5 text-slate-400"><Inline text={c} /></td>)}</tr>))}</tbody></table></div>);
        } else if (/^#{1,3} /.test(l)) {
            const h = l.match(/^#+/)![0].length;
            out.push(<p key={i} className={`${h === 1 ? "text-lg" : "text-sm"} mt-2 font-semibold text-white`}><Inline text={l.replace(/^#+ /, "")} /></p>);
        } else if (/^\s*- /.test(l)) {
            out.push(<p key={i} className="pl-4 -indent-3 text-sm text-slate-300">• <Inline text={l.replace(/^\s*- /, "")} /></p>);
        } else if (l.trim()) {
            out.push(<p key={i} className="text-sm text-slate-300"><Inline text={l} /></p>);
        }
    }
    return <div className="flex flex-col gap-2">{out}</div>;
}
const Doc = ({ title, text }: { title: string; text: string | null }) => text ? (
    <details className="rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]">
        <summary className="cursor-pointer text-sm font-semibold text-white">{title}</summary>
        <div className="mt-3"><Markdown text={text} /></div>
    </details>
) : null;

function Benchmarks({ items }: { items: Benchmark[] }) {
    const { preview, dialog } = useReelPreview();
    if (!items.length) return <p className="text-sm text-slate-500">No verified benchmark reel for this style yet.</p>;
    return (
        <ul className="flex flex-col gap-3">
            {items.map((b) => (
                <li key={b.id} className="rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]">
                    <div className="flex flex-wrap items-center gap-2">
                        <a href={b.url} target="_blank" rel="noreferrer" onClick={preview(b.url)} title="Play the reel here (Cmd-click opens Instagram)" className="group inline-flex items-center gap-1 text-sm font-semibold text-white hover:underline">
                            {b.creator}<ArrowUpRight aria-hidden className="h-3.5 w-3.5 text-slate-500 group-hover:text-slate-300" /><span className="sr-only">(plays the reel here)</span>
                        </a>
                        {b.weak && <Badge label="Weak reference" title={b.weak} cls="bg-amber-500/10 text-amber-200 ring-amber-400/30" />}
                        <span className="text-xs text-slate-500">checked {b.dateChecked}</span>
                    </div>
                    <p className="mt-1 font-mono text-xs text-emerald-300">{shown(b.metrics.views)} views · {shown(b.metrics.likes)} likes · {shown(b.metrics.comments)} comments
                        <span className="ml-2 font-sans text-slate-500">as {b.metrics.source ?? "Instagram"} showed them</span></p>
                    {b.weak && <p className="mt-1 text-xs text-amber-200/80">Weak: {b.weak}</p>}
                    <dl className="mt-2 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[7rem_1fr]">
                        {b.hook && <><dt className="text-slate-500">Hook</dt><dd className="text-slate-200">{b.hook}</dd></>}
                        {b.whyEffective && <><dt className="text-slate-500">Why it works</dt><dd className="text-slate-300">{b.whyEffective}</dd></>}
                        {b.metrics.note && <><dt className="text-slate-500">Note</dt><dd className="text-slate-400">{b.metrics.note}</dd></>}
                        {!!b.inferred?.length && <><dt className="text-slate-500">Inferred</dt><dd className="text-slate-400">{b.inferred.join(", ")}</dd></>}
                    </dl>
                </li>
            ))}
            {dialog && <li className="contents">{dialog}</li>}
        </ul>
    );
}

const tagList = (t: ReelStyle["tags"]) => Object.entries(t).filter(([k]) => ["niches", "formats", "tones"].includes(k)).flatMap(([, v]) => (Array.isArray(v) ? v : [v]));

const demoSrc = (id: string) => `${getApiBaseUrl()}/api/style-library/reel-styles/${id}/demo`;

// Our own demo, muted, playing while the pointer is on it: the reel style and template cards. A template card has no
// detail view to open, so there it keeps the native controls (sound, full screen).
function HoverVideo({ src, label, onClick }: { src: string; label: string; onClick?: () => void }) {
    const v = (
        <video src={`${src}#t=0.5`} muted loop playsInline preload="metadata" aria-label={label} controls={!onClick}
            onMouseEnter={(e) => { e.currentTarget.play().catch(() => {}); }} onMouseLeave={(e) => e.currentTarget.pause()} className="h-full w-full object-cover" />
    );
    const cls = "relative block h-72 w-full overflow-hidden bg-black";
    return onClick ? <button onClick={onClick} className={cls}>{v}<Chip text="Our demo" /></button> : <div className={cls}>{v}<Chip text="Our demo" /></div>;
}

const Chip = ({ text, tone = "text-emerald-200 ring-emerald-400/30" }: { text: string; tone?: string }) =>
    <span className={`pointer-events-none absolute left-2 top-2 rounded-full bg-black/70 px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${tone}`}>{text}</span>;

// One style: what it looks like on the left (our demo, else its strongest reference reel), what it is on the right.
// One style: a header across the top, then what it looks like (a fixed 9:16 frame, pinned while the details scroll) beside what it is.
// Sized by height so the frame, its controls and the row under it always fit the window (the sticky top is 6rem).
const frame = "relative mx-auto aspect-[9/16] h-[min(70vh,640px)] max-w-full overflow-hidden rounded-xl bg-black ring-1 ring-inset ring-white/[0.06] lg:h-[min(640px,calc(100vh-10rem))]";
const panel = "rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]";

function StyleDetail({ s, onBack }: { s: ReelStyle; onBack: () => void }) {
    const [label, why, cls] = STATUS[s.status] ?? [s.status, "", grey];
    const ref = s.benchmark_items.find((b) => embedUrl(b.url));
    const [full, setFull] = useState(false);
    const video = useRef<HTMLVideoElement>(null);
    // Our demo plays muted on arrival, unless the person asked for less motion: then it waits for a press of play.
    useEffect(() => { if (!matchMedia("(prefers-reduced-motion: reduce)").matches) video.current?.play().catch(() => {}); }, [s.id]);
    return (
        <div className="flex flex-col gap-5">
            <header className="flex flex-col gap-3">
                <button onClick={onBack} className={`${btnGhost} self-start !py-1 text-xs`}><ArrowLeft className="h-3.5 w-3.5" /> All styles</button>
                <div className="flex flex-wrap items-center gap-2"><h2 className="text-xl font-semibold text-white">{s.name}</h2><Badge label={label} title={why} cls={cls} /></div>
                <p className="-mt-2 text-sm text-slate-400">Route: {s.route}</p>
            </header>
            <div className="grid gap-6 lg:grid-cols-[360px_minmax(0,1fr)]">
                <aside className="flex flex-col gap-2 lg:sticky lg:top-24 lg:self-start">
                    {s.demo_served ? <>
                        <div className={frame}>
                            <video ref={video} key={s.id} src={demoSrc(s.id)} muted loop controls playsInline preload="metadata" aria-label={`${s.name}: our demo`} className="h-full w-full object-contain" />
                        </div>
                        <div className="flex items-center justify-between">
                            <span className="text-xs text-emerald-200/80">Our demo</span>
                            <button onClick={() => setFull(true)} className={`${btnGhost} !py-1 text-xs`}><Maximize2 className="h-3.5 w-3.5" /> Full screen</button>
                        </div>
                    </> : ref ? <>
                        <div className={`${frame} bg-white`}>
                            <iframe src={embedUrl(ref.url)!} title={`${s.name}: reference reel by ${ref.creator}`} className="absolute inset-0 h-full w-full" />
                        </div>
                        <p className="text-xs text-slate-500">No demo of ours yet. Reference reel by <span className="text-slate-300">{ref.creator}</span>, someone else&apos;s work.</p>
                    </> : <div className={`${frame} grid place-items-center !bg-white/[0.02] text-sm text-slate-500`}>No demo rendered yet</div>}
                    {s.demo && !s.demo_served && <p className="text-xs text-amber-200/80">The demo ({s.demo}) isn&apos;t served here: it is missing, not an .mp4, or outside cs-projects.</p>}
                </aside>
                <div className="flex min-w-0 flex-col gap-5">
                    <dl className={`${panel} grid gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[7rem_1fr]`}>
                        {Object.entries(s.tags).map(([k, v]) => <Fragment key={k}><dt className="capitalize text-slate-500">{k}</dt><dd className="text-slate-300">{Array.isArray(v) ? v.join(", ") : v}</dd></Fragment>)}
                    </dl>
                    <section>
                        <h3 className="mb-2 text-sm font-semibold text-white">Benchmark reels</h3>
                        <Benchmarks items={s.benchmark_items} />
                    </section>
                    <section className={panel}>
                        {s.markdown ? <Markdown text={s.markdown} /> : <p className="text-sm text-slate-500">STYLE.md is missing.</p>}
                    </section>
                </div>
            </div>
            {full && <MediaPreview label={s.name} pieces={[{ src: demoSrc(s.id), video: true }]} onClose={() => setFull(false)} />}
        </div>
    );
}

// What a style looks like, on its card: our demo when one is served (plays on hover; a click opens the style), else its first
// benchmark reel through Instagram's embed, cropped past the embed's account header (someone else's reel, so it says Reference).
function StylePreview({ s, onOpen, onPlay }: { s: ReelStyle; onOpen: () => void; onPlay: (href: string) => (e: React.MouseEvent) => void }) {
    const bm = s.benchmark_items.find((b) => embedUrl(b.url));
    if (s.demo_served) return <HoverVideo src={demoSrc(s.id)} label={`${s.name}: our demo`} onClick={onOpen} />;
    if (!bm) return <div className="grid h-72 place-items-center bg-white/[0.02] text-xs text-slate-500">No preview yet</div>;
    return (
        <div className="relative h-72 overflow-hidden bg-white">
            <iframe src={embedUrl(bm.url)!} title={`${s.name}: reference reel by ${bm.creator}`} loading="lazy" tabIndex={-1}
                className="pointer-events-none absolute inset-x-0 -top-[54px] h-[640px] w-full" />
            <a href={bm.url} target="_blank" rel="noreferrer" onClick={onPlay(bm.url)} aria-label={`Play ${bm.creator}'s reference reel for ${s.name}`}
                className="absolute inset-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/70" />
            <Chip text={`Reference · ${bm.creator}`} tone="text-slate-200 ring-white/20" />
        </div>
    );
}

function ReelStyles() {
    const { preview, dialog } = useReelPreview();
    const [lib, setLib] = useState<ReelLibrary | null>(null);
    const [error, setError] = useState("");
    const [open, setOpen] = useState("");
    const load = useCallback(() => req<ReelLibrary>("/api/style-library/reel-styles").then((d) => { setLib(d); setError(""); }, (e) => setError((e as Error).message)), []);
    useEffect(() => { load(); }, [load]);
    if (error) return <ErrorBanner message={error} onRetry={load} />;
    if (!lib) return <Loading label="Loading reel styles" />;
    const cur = lib.styles.find((s) => s.id === open);
    if (cur) return <StyleDetail s={cur} onBack={() => setOpen("")} />;
    return (
        <div className="flex flex-col gap-4">
            <p className="text-xs text-slate-500">Updated {lib.updated} · {lib.styles.length} styles · benchmarks checked {lib.benchmarksChecked ?? "never"} · shared by every channel; the original-video-creator skill picks from here.</p>
            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {lib.styles.map((s) => {
                    const [label, why, cls] = STATUS[s.status] ?? [s.status, "", grey];
                    return (
                        <li key={s.id} className="flex flex-col overflow-hidden rounded-xl bg-white/[0.02] ring-1 ring-inset ring-white/[0.06]">
                            <StylePreview s={s} onOpen={() => setOpen(s.id)} onPlay={preview} />
                            <button onClick={() => setOpen(s.id)} className="flex flex-1 flex-col gap-2 p-4 text-left transition-colors hover:bg-white/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/70">
                                <span className="flex flex-wrap items-center gap-2"><span className="font-semibold text-white">{s.name}</span><Badge label={label} title={why} cls={cls} /></span>
                                <span className="text-xs text-slate-400">{s.route}</span>
                                <span className="flex flex-wrap gap-1">{tagList(s.tags).slice(0, 8).map((t) => <span key={t} className="rounded-md bg-white/[0.05] px-1.5 py-0.5 text-xs text-slate-300">{t}</span>)}</span>
                                <span className="mt-auto text-xs text-slate-500">{s.benchmark_items.length} benchmark reel{s.benchmark_items.length === 1 ? "" : "s"}{s.demo_served ? " · demo" : ""}</span>
                            </button>
                        </li>
                    );
                })}
            </ul>
            {dialog}
            {!!lib.proposedStyles.length && (
                <section>
                    <h3 className="mb-2 text-sm font-semibold text-white">Proposed, not yet styles</h3>
                    <ul className="flex flex-col gap-2 text-sm">{lib.proposedStyles.map((p) => <li key={p.id}><span className="font-mono text-slate-200">{p.id}</span> <span className="text-slate-400">{p.evidence}</span></li>)}</ul>
                </section>
            )}
            <Doc title={`Caption preset: fixed one word (${lib.captionPresets[0]?.status ?? "unknown"})`} text={lib.captionPreset} />
            <Doc title="Rules: status, rights and audio" text={lib.readme} />
            <Doc title="Demo roadmap" text={lib.roadmap} />
        </div>
    );
}

const sampleUrl = (id: string, n: number | "contact") => `${getApiBaseUrl()}/api/style-library/post-styles/${id}/sample/${n}`;

function PostStyles() {
    const [lib, setLib] = useState<PostLibrary | null>(null);
    const [error, setError] = useState("");
    const [open, setOpen] = useState<PostStyle | null>(null);
    const load = useCallback(() => req<PostLibrary>("/api/style-library/post-styles").then((d) => { setLib(d); setError(""); }, (e) => setError((e as Error).message)), []);
    useEffect(() => { load(); }, [load]);
    if (error) return <ErrorBanner message={error} onRetry={load} />;
    if (!lib) return <Loading label="Loading post styles" />;
    const name = (id: string) => lib.styles.find((s) => s.id === id)?.name ?? id;
    return (
        <div className="flex flex-col gap-4">
            <p className="text-xs text-slate-500">{lib.styles.length} carousel styles · shared by every channel; each channel rotates through them so it doesn&apos;t repeat a look.</p>
            {lib.styles.length ? (
                <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {lib.styles.map((s) => {
                        const users = Object.keys(lib.history).filter((c) => lib.history[c]?.includes(s.id));
                        return (
                            <li key={s.id}>
                                <button onClick={() => setOpen(s)} disabled={!s.samples} title={s.samples ? "Show the sample slides" : "No samples rendered yet"}
                                    className="flex h-full w-full flex-col gap-2 rounded-xl bg-white/[0.02] p-4 text-left ring-1 ring-inset ring-white/[0.06] transition-colors hover:bg-white/[0.05] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 disabled:cursor-default disabled:hover:bg-white/[0.02]">
                                    {s.samples
                                        // eslint-disable-next-line @next/next/no-img-element
                                        ? <img src={sampleUrl(s.id, "contact")} alt={`${s.name}: sample slides`} loading="lazy" className="w-full rounded-lg bg-black/30" />
                                        : <span className="grid h-16 w-full place-items-center rounded-lg bg-white/[0.03] text-xs text-slate-500">No samples yet</span>}
                                    <span className="flex flex-wrap items-center gap-2">
                                        <span className="font-semibold text-white">{s.name}</span>
                                        {s.extends && <Badge label={`extends ${name(s.extends)}`} cls={grey} />}
                                        {s.ai_art === "optional" && <Badge label="AI art optional" title="Slides may carry an AI-generated image" cls="bg-violet-500/10 text-violet-200 ring-violet-400/30" />}
                                    </span>
                                    <span className="flex flex-wrap gap-1">{[...s.mood, ...s.topics].map((t, i) => <span key={`${t}-${i}`} className="rounded-md bg-white/[0.05] px-1.5 py-0.5 text-xs text-slate-300">{t}</span>)}</span>
                                    {!!users.length && <span className="mt-auto text-xs text-slate-500">last used by {users.join(", ")}</span>}
                                </button>
                            </li>
                        );
                    })}
                </ul>
            ) : <Empty>No post styles yet.</Empty>}
            {open && <MediaPreview label={open.name} onClose={() => setOpen(null)}
                pieces={Array.from({ length: open.samples }, (_, i) => ({ src: sampleUrl(open.id, i + 1), video: false }))} />}
            <Doc title="About the post styles" text={lib.readme} />
        </div>
    );
}

const isColor = (v: unknown) => typeof v === "string" && /^#[0-9a-f]{3,8}$/i.test(v);

function CreativeStudio() {
    const [d, setD] = useState<CsLibraries | null>(null);
    const [error, setError] = useState("");
    const load = useCallback(() => { setD(null); req<CsLibraries>("/api/style-library/creative-studio").then((x) => { setD(x); setError(""); }, (e) => setError((e as Error).message)); }, []);
    useEffect(() => { load(); }, [load]);
    if (error) return <ErrorBanner message={error} onRetry={load} />;
    if (!d) return <Loading label="Asking Creative Studio" />;
    if (!d.available) return (
        <div className="flex flex-col items-center gap-3 py-8 text-center">
            <p className="text-sm font-semibold text-white">Creative Studio unavailable</p>
            <p className="max-w-lg text-sm text-slate-500">{d.reason}. Its templates and styles show up here when Content Garden can run Creative Studio&apos;s MCP server.</p>
            <button onClick={load} className={`${btnGhost} !py-1 text-xs`}>Retry</button>
        </div>
    );
    const kinds = d.styles.kinds.filter((k) => d.styles.groups.some((g) => g.kind === k));
    return (
        <div className="flex flex-col gap-6">
            <p className="text-xs text-slate-500">Live from Creative Studio (its MCP tools list_template_library and list_styles). Edit them in Creative Studio&apos;s studio.</p>
            {[...d.templates.problems, ...d.styles.problems].map((p) => <p key={p} className="text-xs text-amber-200">Not loaded: {p}</p>)}
            <section>
                <h3 className="mb-2 text-sm font-semibold text-white">Short-form templates <span className="font-normal text-slate-500">{d.templates.items.length}</span></h3>
                <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {d.templates.items.map((t) => (
                        <li key={`${t.source}:${t.id}`} className="flex flex-col overflow-hidden rounded-xl bg-white/[0.02] ring-1 ring-inset ring-white/[0.06]">
                            {t.demo_served && <HoverVideo src={`${getApiBaseUrl()}/api/style-library/templates/${t.id}/demo`} label={`${t.name}: our demo`} />}
                            <div className="flex flex-col gap-1.5 p-4">
                            <span className="flex flex-wrap items-center gap-2"><span className="font-semibold text-white">{t.name}</span><Badge label={t.source === "builtin" ? "Built-in" : "Library"} cls={grey} /></span>
                            <span className="text-xs text-slate-500">{t.category} · v{t.version}{t.versions > 1 ? ` of ${t.versions}` : ""} · {t.aspect} · {t.durationS} s · {t.shots} shots</span>
                            <span className="text-sm text-slate-400">{t.description}</span>
                            {!!t.cameras?.length && <span className="text-xs text-slate-500">Cameras: {t.cameras.join(", ")}</span>}
                            {t.warnings?.map((w) => <span key={w} className="text-xs text-amber-200">{w}</span>)}
                            </div>
                        </li>
                    ))}
                </ul>
            </section>
            <section>
                <h3 className="mb-2 text-sm font-semibold text-white">Style groups <span className="font-normal text-slate-500">{d.styles.groups.length}</span></h3>
                <div className="flex flex-col gap-4">
                    {kinds.map((k) => (
                        <div key={k}>
                            <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">{k}</p>
                            <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                                {d.styles.groups.filter((g) => g.kind === k).map((g) => (
                                    <li key={g.id} className="rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]">
                                        <span className="flex flex-wrap items-center gap-2"><span className="font-semibold text-white">{g.name}</span>{g.builtIn && <Badge label="Built-in" cls={grey} />}</span>
                                        {!!g.tags.length && <p className="mt-1 text-xs text-slate-500">{g.tags.join(", ")}</p>}
                                        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
                                            {Object.entries(g.tokens).map(([key, v]) => (
                                                <Fragment key={key}><dt className="text-slate-500">{key}</dt>
                                                    <dd className="flex min-w-0 items-center gap-1.5 truncate text-slate-300">{isColor(v) && <span className="h-3 w-3 flex-none rounded-sm ring-1 ring-white/20" style={{ background: v as string }} />}{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></Fragment>
                                            ))}
                                        </dl>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    ))}
                </div>
            </section>
            {!!d.styles.stacks.length && (
                <section>
                    <h3 className="mb-2 text-sm font-semibold text-white">Stacks</h3>
                    <ul className="flex flex-col gap-1 text-sm">{d.styles.stacks.map((s) => <li key={s.id}><span className="text-white">{s.name}</span> <span className="text-slate-500">{s.groups.join(" → ")}</span></li>)}</ul>
                </section>
            )}
        </div>
    );
}

const length = (ms: number | null) => (ms ? `${Math.floor(ms / 60000)}:${String(Math.round(ms / 1000) % 60).padStart(2, "0")}` : "");
const ADS_TIP = "Meta's is_ads_eligible: whether the track can be used in ads. It says nothing about organic posts, and Meta leaves it out for many tracks.";
const Ads = ({ v }: { v: boolean | number | null }) =>
    v == null ? <Badge label="unknown" title="Meta didn't say" cls={grey} />
        : v ? <Badge label="yes" cls="bg-emerald-500/10 text-emerald-200 ring-emerald-400/30" />
        : <Badge label="no" cls="bg-amber-500/10 text-amber-200 ring-amber-400/30" />;
const TrackTitle = ({ t }: { t: { audio_id: string; title: string; link: string } }) =>
    <a href={listenUrl(t)} target="_blank" rel="noreferrer" title="Listen on Instagram" className="text-white hover:underline">{t.title}</a>;

// One account's tracks, fetched from Instagram's Audio API by the backend (which saves every one into ig_audio, under this account).
function Browse({ acc, onSaved, onClose }: { acc: Account; onSaved: () => void; onClose: () => void }) {
    const [q, setQ] = useState("");
    const [shown, setShown] = useState<{ q: string; tracks: Found[] } | null>(null);
    const [busy, setBusy] = useState(true);  // opening the panel fetches the trending tracks
    const [err, setErr] = useState("");
    const ask = useCallback((query: string) => req<Found[]>(`/api/instagram/${acc.id}/audio${query ? `?q=${encodeURIComponent(query)}` : ""}`)
        .then((tracks) => { setShown({ q: query, tracks }); setErr(""); onSaved(); }, (e) => setErr((e as Error).message))
        .finally(() => setBusy(false)), [acc.id, onSaved]);
    const fetchTracks = (query: string) => { setBusy(true); ask(query); };
    useEffect(() => { ask(""); }, [ask]);
    return (
        <section className={`${card} flex flex-col gap-3 p-4`} aria-label={`Browse music for ${acc.name}`}>
            <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold text-white">Browse music: {acc.name}</h3>
                <span className="flex-1" />
                <button onClick={onClose} className={`${btnGhost} !py-1 text-xs`}>Close</button>
            </div>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); fetchTracks(q.trim()); }}>
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search Instagram's music by keyword (song or artist)" maxLength={100} className={inputCls} aria-label="Search Instagram's music" />
                <button type="submit" disabled={busy || !q.trim()} className={`${btnPrimary} !py-1 text-xs`}>Search</button>
                <button type="button" disabled={busy} onClick={() => { setQ(""); fetchTracks(""); }} className={`${btnGhost} !py-1 text-xs whitespace-nowrap`}>Trending</button>
            </form>
            {err && <ErrorBanner message={err} onRetry={() => fetchTracks(shown?.q ?? "")} />}
            {busy ? <Loading label="Asking Instagram" /> : shown && (
                <>
                    <p className="text-xs text-slate-400">
                        {shown.q ? `${shown.tracks.length} tracks for “${shown.q}”` : `${shown.tracks.length} trending tracks`}, all saved to the library under {acc.name}.
                        Instagram returns one page and only music cleared for apps, so the Instagram app may show more.
                    </p>
                    {shown.tracks.length ? (
                        <ul className="grid gap-1 sm:grid-cols-2">{shown.tracks.map((t, i) => (
                            <li key={t.audio_id} className="flex items-center gap-2 rounded-lg px-2 py-1 text-sm hover:bg-white/[0.03]">
                                {!shown.q && <span className="w-6 flex-none font-mono text-xs text-slate-500">#{i + 1}</span>}
                                <span className="min-w-0 flex-1 truncate"><TrackTitle t={t} /> <span className="text-slate-400">· {t.artist}</span></span>
                                <span className="font-mono text-xs text-slate-500">{length(t.duration_ms)}</span>
                                <span title={ADS_TIP}><Ads v={t.is_ads_eligible} /></span>
                            </li>))}</ul>
                    ) : <p className="text-sm text-slate-400">Instagram returned no tracks.</p>}
                </>
            )}
        </section>
    );
}

function Music() {
    const [d, setD] = useState<{ tracks: Track[]; ig: Account[] } | null>(null);
    const [error, setError] = useState("");
    const [browsing, setBrowsing] = useState<string | null>(null);
    const load = useCallback(() => Promise.all([req<Track[]>("/api/instagram/audio/library"), req<Account[]>("/api/style-library/music-accounts")])
        .then(([tracks, ig]) => { setD({ tracks, ig }); setError(""); }, (e) => setError((e as Error).message)), []);
    useEffect(() => { load(); }, [load]);
    if (error) return <ErrorBanner message={error} onRetry={load} />;
    if (!d) return <Loading label="Loading the music library" />;
    const acc = d.ig.find((x) => x.id === browsing);
    const dest = (id: string | null) => d.ig.find((x) => x.id === id)?.name ?? "";
    return (
        <div className="flex flex-col gap-6">
            <section className="flex flex-col gap-3 text-sm text-slate-400">
                <p>Browse an account&apos;s trending tracks or search Instagram&apos;s music for it. Every track Instagram returns is saved here under that account, and Creative Studio reads them (<code>openclip_music</code>). Instagram&apos;s music (the Audio API) answers only Facebook / Unified login tokens; connect an account with one on the Channels page.</p>
                {d.ig.length ? <ul className="flex flex-col gap-2">{d.ig.map((x) => (
                    <li key={x.id} className="flex flex-wrap items-center gap-2"><span className="min-w-40 text-slate-200">{x.name}</span>
                        {x.unified_login ? <Badge label="Unified login: can read music" cls="bg-emerald-500/10 text-emerald-200 ring-emerald-400/30" />
                            : x.connected ? <Badge label="Instagram Login token: can't read music" cls="bg-amber-500/10 text-amber-200 ring-amber-400/30" />
                            : <Badge label={x.ig_username ? `not connected (no saved token for @${x.ig_username})` : "not connected"} cls={grey} />}
                        <button onClick={() => setBrowsing(x.id)} disabled={!x.unified_login} aria-pressed={browsing === x.id}
                            title={x.unified_login ? `Fetch ${x.name}'s trending tracks from Instagram` : "Needs a Unified login token (Channels page)"}
                            className={`${btnGhost} !py-1 text-xs disabled:opacity-40`}>Browse music</button>
                        <span className="text-xs text-slate-500">{d.tracks.filter((t) => t.destination_id === x.id).length} saved</span></li>))}</ul>
                    : <p>No Instagram channel yet.</p>}
                <p className="text-xs text-slate-500">Saving a track attaches it to nothing: our own reels use our own music beds, and an Instagram track is attached only by a person, at approval.</p>
            </section>
            {acc && <Browse key={acc.id} acc={acc} onSaved={load} onClose={() => setBrowsing(null)} />}
            {d.tracks.length ? (
                <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                        <thead><tr className="text-xs text-slate-500"><th className="px-2 py-2">Track</th><th className="px-2 py-2">Artist</th><th className="px-2 py-2">Length</th><th className="px-2 py-2">Channel</th><th className="px-2 py-2">Trending</th><th className="px-2 py-2" title={ADS_TIP}>Ads eligible</th><th className="px-2 py-2">Last seen</th></tr></thead>
                        <tbody>{d.tracks.map((t) => (
                            <tr key={`${t.audio_id}:${t.destination_id}`} className="border-t border-white/[0.06]">
                                <td className="px-2 py-2"><TrackTitle t={t} /></td>
                                <td className="px-2 py-2 text-slate-300">{t.artist}</td>
                                <td className="px-2 py-2 font-mono text-xs text-slate-400">{length(t.duration_ms)}</td>
                                <td className="px-2 py-2 text-slate-300">{dest(t.destination_id)}</td>
                                <td className="px-2 py-2 text-slate-400">{t.trending_rank ? `#${t.trending_rank}` : <span className="text-slate-500" title="Found by a search, or no longer trending">search</span>}</td>
                                <td className="px-2 py-2"><Ads v={t.is_ads_eligible} /></td>
                                <td className="px-2 py-2 text-slate-500">{t.last_seen}</td>
                            </tr>))}</tbody>
                    </table>
                </div>
            ) : <p className="py-4 text-center text-sm text-slate-400">No Instagram tracks saved yet. Browse an account above to fetch its trending tracks.</p>}
        </div>
    );
}

const TABS = [["reel", "Reel styles"], ["post", "Post styles"], ["cs", "Creative Studio"], ["music", "Music"]] as const;
type Tab = (typeof TABS)[number][0];

export default function StyleLibraryPage() {
    const [tab, setTab] = useState<Tab>("reel");
    const keys = (e: React.KeyboardEvent) => {
        const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!step) return;
        const next = TABS[(TABS.findIndex(([t]) => t === tab) + step + TABS.length) % TABS.length][0];
        setTab(next);
        document.getElementById(`lib-tab-${next}`)?.focus();
    };
    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader title="Library" subtitle="The styles, templates and music videos are made from. Reel styles come from the shared Reel Style Library, post styles from the shared carousel style library, and templates and styles from Creative Studio, read-only here; music is fetched from Instagram when you browse an account." />
            <div className={`${card} flex flex-col gap-4 p-5`}>
                <div role="tablist" aria-label="Library" className="flex flex-wrap gap-2" onKeyDown={keys}>
                    {TABS.map(([t, label]) => (
                        <button key={t} id={`lib-tab-${t}`} role="tab" aria-selected={tab === t} aria-controls="lib-panel" tabIndex={tab === t ? 0 : -1} onClick={() => setTab(t)}
                            className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${tab === t ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 active:bg-white/10"}`}>
                            {label}
                        </button>
                    ))}
                </div>
                <div id="lib-panel" role="tabpanel" aria-labelledby={`lib-tab-${tab}`}>
                    {tab === "reel" ? <ReelStyles /> : tab === "post" ? <PostStyles /> : tab === "cs" ? <CreativeStudio /> : <Music />}
                </div>
            </div>
        </div>
    );
}
