"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import { PageHeader, ErrorBanner, btnGhost, card, embedUrl, useReelPreview } from "@/components/library/ui";
import { req } from "@/lib/library";
import { getApiBaseUrl } from "@/lib/api";

// Library: read-only views of the style libraries (backend/style_library.py). The Reel Style Library is read from its folder,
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
interface CsTemplate { id: string; name: string; description: string; source: string; category: string; version: number; versions: number; aspect: string; durationS: number; shots: number; cameras: string[]; warnings: string[]; demo_served?: boolean }
interface CsGroup { id: string; kind: string; name: string; tags: string[]; builtIn?: boolean; tokens: Record<string, unknown>; notes?: string }
type CsLibraries = { available: false; reason: string } | {
    available: true; templates: { items: CsTemplate[]; problems: string[] }; styles: { groups: CsGroup[]; stacks: { id: string; name: string; groups: string[] }[]; kinds: string[]; problems: string[] };
};
interface Account { id: string; name: string; ig_username: string | null; connected: boolean; unified_login: boolean }
interface Track { audio_id: string; title: string; artist: string; duration_ms: number | null; link: string; destination_id: string | null; trending_rank: number | null; last_seen: string }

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
function StyleDetail({ s, onBack }: { s: ReelStyle; onBack: () => void }) {
    const [label, why, cls] = STATUS[s.status] ?? [s.status, "", grey];
    const ref = s.benchmark_items.find((b) => embedUrl(b.url));
    return (
        <div className="flex flex-col gap-5">
            <button onClick={onBack} className={`${btnGhost} self-start !py-1 text-xs`}><ArrowLeft className="h-3.5 w-3.5" /> All styles</button>
            <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
                <aside className="flex flex-col gap-2 lg:sticky lg:top-24 lg:self-start">
                    {s.demo_served ? <>
                        <video controls playsInline preload="metadata" src={demoSrc(s.id)} className="aspect-[9/16] w-full rounded-xl bg-black object-contain" />
                        <p className="text-xs text-emerald-200/80">Our demo</p>
                    </> : ref ? <>
                        <iframe src={embedUrl(ref.url)!} title={`${s.name}: reference reel by ${ref.creator}`} className="h-[min(78vh,640px)] w-full rounded-xl bg-white" />
                        <p className="text-xs text-slate-500">No demo of ours yet. Reference reel by <span className="text-slate-300">{ref.creator}</span>, someone else&apos;s work.</p>
                    </> : <div className="grid aspect-[9/16] place-items-center rounded-xl bg-white/[0.02] text-sm text-slate-500 ring-1 ring-inset ring-white/[0.06]">No demo rendered yet</div>}
                    {s.demo && !s.demo_served && <p className="text-xs text-amber-200/80">The demo ({s.demo}) isn&apos;t served here: it is missing, not an .mp4, or outside cs-projects.</p>}
                </aside>
                <div className="flex min-w-0 flex-col gap-5">
                    <div>
                        <div className="flex flex-wrap items-center gap-2"><h2 className="text-xl font-semibold text-white">{s.name}</h2><Badge label={label} title={why} cls={cls} /></div>
                        <p className="mt-1 text-sm text-slate-400">Route: {s.route}</p>
                        <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[7rem_1fr]">
                            {Object.entries(s.tags).map(([k, v]) => <Fragment key={k}><dt className="capitalize text-slate-500">{k}</dt><dd className="text-slate-300">{Array.isArray(v) ? v.join(", ") : v}</dd></Fragment>)}
                        </dl>
                    </div>
                    <section>
                        <h3 className="mb-2 text-sm font-semibold text-white">Benchmark reels</h3>
                        <Benchmarks items={s.benchmark_items} />
                    </section>
                    <section className="rounded-xl bg-white/[0.02] p-4 ring-1 ring-inset ring-white/[0.06]">
                        {s.markdown ? <Markdown text={s.markdown} /> : <p className="text-sm text-slate-500">STYLE.md is missing.</p>}
                    </section>
                </div>
            </div>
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

function Music() {
    const [d, setD] = useState<{ tracks: Track[]; ig: Account[] } | null>(null);
    const [error, setError] = useState("");
    const load = useCallback(() => Promise.all([req<Track[]>("/api/instagram/audio/library"), req<Account[]>("/api/style-library/music-accounts")])
        .then(([tracks, ig]) => { setD({ tracks, ig }); setError(""); }, (e) => setError((e as Error).message)), []);
    useEffect(() => { load(); }, [load]);
    if (error) return <ErrorBanner message={error} onRetry={load} />;
    if (!d) return <Loading label="Loading the music library" />;
    if (!d.tracks.length) return (
        <div className="mx-auto flex max-w-xl flex-col gap-3 py-8 text-sm text-slate-400">
            <p className="text-center font-semibold text-white">No Instagram tracks saved yet</p>
            <p>This library fills itself: each time a person opens a Reel&apos;s track picker, Instagram&apos;s trending tracks for that account are saved here. Instagram&apos;s music (the Audio API) answers only Facebook / Unified login tokens, so an account has to be connected with one first, on the Channels page.</p>
            {d.ig.length ? <ul className="flex flex-col gap-1">{d.ig.map((x) => (
                <li key={x.id} className="flex items-center gap-2"><span className="text-slate-200">{x.name}</span>
                    {x.unified_login ? <Badge label="Unified login: can read music" cls="bg-emerald-500/10 text-emerald-200 ring-emerald-400/30" />
                        : x.connected ? <Badge label="Instagram Login token: can't read music" cls="bg-amber-500/10 text-amber-200 ring-amber-400/30" />
                        : <Badge label={x.ig_username ? `not connected (no saved token for @${x.ig_username})` : "not connected"} cls={grey} />}</li>))}</ul>
                : <p>No Instagram channel yet.</p>}
            <p className="text-xs text-slate-500">Our own reels use our own music beds; an Instagram track is attached only by a person, at approval.</p>
        </div>
    );
    const dest = (id: string | null) => d.ig.find((x) => x.id === id)?.name ?? "";
    return (
        <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
                <thead><tr className="text-xs text-slate-500"><th className="px-2 py-2">Track</th><th className="px-2 py-2">Artist</th><th className="px-2 py-2">Length</th><th className="px-2 py-2">Trending</th><th className="px-2 py-2">Last seen</th></tr></thead>
                <tbody>{d.tracks.map((t) => (
                    <tr key={t.audio_id} className="border-t border-white/[0.06]">
                        <td className="px-2 py-2">{t.link ? <a href={t.link} target="_blank" rel="noreferrer" className="text-white hover:underline">{t.title}</a> : <span className="text-white">{t.title}</span>}</td>
                        <td className="px-2 py-2 text-slate-300">{t.artist}</td>
                        <td className="px-2 py-2 font-mono text-xs text-slate-400">{t.duration_ms ? `${Math.floor(t.duration_ms / 60000)}:${String(Math.round(t.duration_ms / 1000) % 60).padStart(2, "0")}` : ""}</td>
                        <td className="px-2 py-2 text-slate-400">{t.trending_rank ? `#${t.trending_rank}${dest(t.destination_id) ? ` on ${dest(t.destination_id)}` : ""}` : ""}</td>
                        <td className="px-2 py-2 text-slate-500">{t.last_seen}</td>
                    </tr>))}</tbody>
            </table>
        </div>
    );
}

const TABS = [["reel", "Reel styles"], ["cs", "Creative Studio"], ["music", "Music"]] as const;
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
            <PageHeader title="Library" subtitle="The styles, templates and music videos are made from. Read-only here: reel styles come from the shared Reel Style Library, templates and styles from Creative Studio, and music from Instagram." />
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
                    {tab === "reel" ? <ReelStyles /> : tab === "cs" ? <CreativeStudio /> : <Music />}
                </div>
            </div>
        </div>
    );
}
