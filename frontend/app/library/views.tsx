"use client";
import { useEffect, useState, type ReactNode } from "react";
import { Icon } from "@/components/ds/icons";
import { Button, Card, focusRing } from "@/components/ds/primitives";
import { SegmentedControl } from "@/components/ds/controls";
import { DataTable, type Column } from "@/components/ds/data";
import { EmptyState, Skeleton } from "@/components/ds/feedback";
import { Drawer } from "@/components/ds/overlay";
import { getApiBaseUrl } from "@/lib/api";
import { req } from "@/lib/library";
import { listenUrl } from "@/lib/originals";
import { getResearch, listResearch, listTrends, type ChannelResearch, type LaunchItem, type ReelItem, type ResearchChannel } from "@/lib/trends";
import { cn } from "@/lib/utils";

// The five libraries behind Library. Everything here is read-only: Reel and carousel styles come from the style-library folders,
// templates from Creative Studio, research from the research folders, music from Content Garden's own ig_audio table.
export type Reel = { id: string; name: string; status: "spec-only" | "demo-rendered" | "production-ready"; tags: Record<string, string[] | string>; demo_served: boolean;
  benchmark_items: { id: string; url: string; creator: string; metrics: { views: string | null; likes: string | null }; hook?: string; whyEffective?: string }[] };
export type ReelLib = { updated: string; styles: Reel[]; benchmarksChecked: string | null };
export type PostStyle = { id: string; name: string; mood: string[]; topics: string[]; fonts: string[]; samples: number };
export type PostLib = { styles: PostStyle[] };
export type Template = { id: string; name: string; description: string; category: string; aspect: string; durationS: number; shots: number; demo_served: boolean };
export type Cs = { available: false; reason: string } | { available: true; templates: { items: Template[] } };
export type Account = { id: string; name: string; ig_username: string | null; connected: boolean; unified_login: boolean };
export type Track = { audio_id: string; title: string; artist: string; duration_ms: number | null; link: string; destination_id: string | null; trending_rank: number | null; is_ads_eligible: number | boolean | null };

const api = (p: string) => `${getApiBaseUrl()}/api/style-library/${p}`;
export const loaders = {
  reels: () => req<ReelLib>("/api/style-library/reel-styles"),
  posts: () => req<PostLib>("/api/style-library/post-styles"),
  cs: () => req<Cs>("/api/style-library/creative-studio"),
  accounts: () => req<Account[]>("/api/style-library/music-accounts"),
  tracks: () => req<Track[]>("/api/instagram/audio/library"),
  research: async () => {
    const chans = await listResearch();
    const done = await Promise.all(chans.filter((c) => c.channel).map((c) => getResearch(c.channel!).then((r) => [c.channel!, r] as const).catch(() => null)));
    const trends = await listTrends().catch(() => []);
    return { chans, by: Object.fromEntries(done.filter((x) => x !== null)) as Record<string, ChannelResearch>, niche: trends.flatMap((t) => (t.results?.taking_off ?? []).map((v) => ({ ...v, destination_id: t.destination_id }))) };
  },
};
export type Research = Awaited<ReturnType<typeof loaders.research>>;

/** One request, with its own loading and error state so a slow library never blocks the others. */
export function useLoad<T>(fn: () => Promise<T>) {
  const [s, set] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  const [n, setN] = useState(0);
  useEffect(() => {
    let live = true;
    fn().then((data) => live && set({ data, error: null }), (e: Error) => live && set({ data: null, error: e.message || "Can't load this" }));
    return () => { live = false; };
  }, [fn, n]);
  return { ...s, retry: () => { set({ data: null, error: null }); setN((x) => x + 1); } };
}

export const Chip = ({ children }: { children: ReactNode }) => <li className="rounded-full bg-panel2 px-2.5 py-1 text-meta text-muted">{children}</li>;
const fail = (error: string, retry: () => void) => <EmptyState icon="warning" title="Can't load this library" action={<Button onClick={retry}>Try again</Button>}>{error}</EmptyState>;
const grid = (n = 6) => <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: n }, (_, i) => <Skeleton key={i} className="h-36 w-full" />)}</div>;
const link = cn("text-accent-text underline-offset-[3px] hover:underline", focusRing);
const filterBox = (q: string, set: (v: string) => void, label: string) => (
  <>
    <label className="sr-only" htmlFor="lib-filter">{label}</label>
    <input id="lib-filter" type="search" value={q} onChange={(e) => set(e.target.value)} placeholder="Filter" className={cn("h-10 w-full max-w-xs rounded-btn border border-line bg-card px-3 text-body placeholder:text-muted", focusRing)} />
  </>
);
// eslint-disable-next-line @next/next/no-img-element
const Img = ({ src, alt, className }: { src: string; alt: string; className: string }) => <img src={src} alt={alt} loading="lazy" className={cn("w-full rounded-btn bg-thumb object-cover", className)} />;
const tagList = (t: Reel["tags"]) => Object.values(t).flat();

// ---- Reel styles -----------------------------------------------------------------------------------------------------------------
const REEL_STATUS = { "spec-only": "Spec only", "demo-rendered": "Demo rendered", "production-ready": "Production ready" } as const;

export function ReelStyles({ onUse }: { onUse: () => void }) {
  const { data, error, retry } = useLoad(loaders.reels);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Reel | null>(null);
  if (error) return fail(error, retry);
  if (!data) return grid();
  const rows = data.styles.filter((s) => !q.trim() || `${s.name} ${tagList(s.tags).join(" ")}`.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">{filterBox(q, setQ, "Filter reel styles")}<p className="text-meta text-muted">{data.styles.length} styles{data.benchmarksChecked ? ` · benchmarks checked ${data.benchmarksChecked}` : ""}</p></div>
      {rows.length === 0 ? <EmptyState icon="reel" title="No style matches">Try a niche, tone or format.</EmptyState> : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rows.map((s) => (
            <li key={s.id}>
              <button type="button" onClick={() => setOpen(s)} className={cn("m-press flex h-full w-full flex-col gap-3 rounded-card border border-line bg-card p-4 text-left shadow-ds-sm hover:bg-panel", focusRing)}>
                <span className="flex items-start gap-2"><span className="flex-1 font-semibold">{s.name}</span><span className="rounded-full bg-panel2 px-2.5 py-1 text-meta text-ink">{REEL_STATUS[s.status]}</span></span>
                <ul className="flex flex-wrap gap-1.5">{tagList(s.tags).slice(0, 4).map((t) => <Chip key={t}>{t}</Chip>)}</ul>
                <span className="mt-auto text-meta text-muted">{s.demo_served ? "Has a demo video" : "No demo video yet"} · {s.benchmark_items.length} benchmark {s.benchmark_items.length === 1 ? "reel" : "reels"}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.name ?? "Reel style"}>
        {open && (
          <div className="flex flex-col gap-4 text-body">
            {open.demo_served ? <video controls preload="metadata" src={api(`reel-styles/${open.id}/demo`)} className="max-h-[420px] w-full rounded-card bg-thumb" /> : <p className="rounded-btn bg-panel2 p-3 text-muted">No demo video has been rendered for this style.</p>}
            <span className="self-start rounded-full bg-panel2 px-2.5 py-1 text-meta text-ink">{REEL_STATUS[open.status]}</span>
            <dl className="flex flex-col gap-2">{Object.entries(open.tags).map(([k, v]) => <div key={k}><dt className="text-meta capitalize text-muted">{k}</dt><dd>{Array.isArray(v) ? v.join(", ") : v}</dd></div>)}</dl>
            {open.benchmark_items.length > 0 && (
              <section><h3 className="mb-1 text-cardt">Reels that use it</h3><p className="mb-2 text-meta text-muted">Other creators&rsquo; reels, not your numbers.</p>
                <ul className="flex flex-col gap-2">{open.benchmark_items.map((b) => <li key={b.id} className="rounded-btn bg-card p-2.5"><a href={b.url} target="_blank" rel="noreferrer" className={link}>@{b.creator}<span className="sr-only"> (new tab)</span></a><span className="block text-meta text-muted">{b.metrics.views ?? "views not shown"} views · {b.metrics.likes ?? "likes not shown"} likes</span>{b.hook && <span className="mt-1 block">{b.hook}</span>}</li>)}</ul></section>
            )}
            <Button variant="primary" icon="create" onClick={() => { setOpen(null); onUse(); }}>Use in a post</Button>
          </div>
        )}
      </Drawer>
    </div>
  );
}

// ---- Carousel (post) styles ------------------------------------------------------------------------------------------------------
export function CarouselStyles({ onUse }: { onUse: () => void }) {
  const { data, error, retry } = useLoad(loaders.posts);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<PostStyle | null>(null);
  if (error) return fail(error, retry);
  if (!data) return grid();
  const rows = data.styles.filter((s) => !q.trim() || `${s.name} ${s.mood.join(" ")} ${s.topics.join(" ")}`.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">{filterBox(q, setQ, "Filter carousel styles")}<p className="text-meta text-muted">{data.styles.length} styles · each brand rotates so no look repeats</p></div>
      {rows.length === 0 ? <EmptyState icon="carousel" title="No style matches">Try a mood or topic.</EmptyState> : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {rows.map((s) => (
            <li key={s.id}>
              <button type="button" onClick={() => setOpen(s)} className={cn("m-press flex h-full w-full flex-col gap-3 rounded-card border border-line bg-card p-3 text-left shadow-ds-sm hover:bg-panel", focusRing)}>
                {s.samples > 0 && <Img src={api(`post-styles/${s.id}/sample/contact`)} alt={`${s.name} sample slides`} className="aspect-[16/10]" />}
                <span className="font-semibold">{s.name}</span>
                <ul className="flex flex-wrap gap-1.5">{s.mood.slice(0, 4).map((m) => <Chip key={m}>{m}</Chip>)}</ul>
              </button>
            </li>
          ))}
        </ul>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.name ?? "Carousel style"}>
        {open && (
          <div className="flex flex-col gap-4 text-body">
            <div className="grid grid-cols-2 gap-2">{Array.from({ length: open.samples }, (_, i) => <Img key={i} src={api(`post-styles/${open.id}/sample/${i + 1}`)} alt={`${open.name}, slide ${i + 1}`} className="aspect-[4/5]" />)}</div>
            {open.samples === 0 && <p className="rounded-btn bg-panel2 p-3 text-muted">No sample slides yet.</p>}
            <dl className="flex flex-col gap-2">
              <div><dt className="text-meta text-muted">Mood</dt><dd>{open.mood.join(", ") || "None listed"}</dd></div>
              <div><dt className="text-meta text-muted">Topics</dt><dd>{open.topics.join(", ") || "Any"}</dd></div>
              <div><dt className="text-meta text-muted">Fonts</dt><dd>{open.fonts.join(", ") || "None listed"}</dd></div>
            </dl>
            <Button variant="primary" icon="create" onClick={() => { setOpen(null); onUse(); }}>Use in a post</Button>
          </div>
        )}
      </Drawer>
    </div>
  );
}

// ---- Creative Studio templates ---------------------------------------------------------------------------------------------------
export function Templates({ onUse }: { onUse: () => void }) {
  const { data, error, retry } = useLoad(loaders.cs);
  const [open, setOpen] = useState<Template | null>(null);
  if (error) return fail(error, retry);
  if (!data) return grid(3);
  if (!data.available) return <EmptyState icon="reel" title="Creative Studio isn't reachable" action={<Button onClick={retry}>Try again</Button>}>{data.reason}</EmptyState>;
  const items = data.templates.items;
  if (!items.length) return <EmptyState icon="reel" title="No templates yet">Templates saved in Creative Studio appear here.</EmptyState>;
  return (
    <div className="flex flex-col gap-4">
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((t) => (
          <li key={t.id}>
            <button type="button" onClick={() => setOpen(t)} className={cn("m-press flex h-full w-full flex-col gap-2 rounded-card border border-line bg-card p-4 text-left shadow-ds-sm hover:bg-panel", focusRing)}>
              <span className="font-semibold">{t.name}</span>
              <span className="line-clamp-2 text-body text-muted">{t.description}</span>
              <span className="mt-auto text-meta text-muted">{t.durationS} s · {t.shots} shots · {t.aspect} · {t.category}</span>
            </button>
          </li>
        ))}
      </ul>
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.name ?? "Template"}>
        {open && (
          <div className="flex flex-col gap-4 text-body">
            {open.demo_served ? <video controls preload="metadata" src={api(`templates/${open.id}/demo`)} className="max-h-[420px] w-full rounded-card bg-thumb" /> : <p className="rounded-btn bg-panel2 p-3 text-muted">No demo video for this template yet.</p>}
            <p>{open.description}</p>
            <p className="text-meta text-muted">{open.durationS} s · {open.shots} shots · {open.aspect} · {open.category}</p>
            <Button variant="primary" icon="create" onClick={() => { setOpen(null); onUse(); }}>Use in a post</Button>
          </div>
        )}
      </Drawer>
    </div>
  );
}

// ---- Music -----------------------------------------------------------------------------------------------------------------------
const mmss = (ms: number | null) => (ms ? `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}` : "–");

export function Music() {
  const accounts = useLoad(loaders.accounts), tracks = useLoad(loaders.tracks);
  const [pick, setPick] = useState("all");
  if (accounts.error || tracks.error) return fail((accounts.error ?? tracks.error)!, () => { accounts.retry(); tracks.retry(); });
  if (!accounts.data || !tracks.data) return grid(3);
  const rows = tracks.data.filter((t) => pick === "all" || t.destination_id === pick).sort((a, b) => (a.trending_rank ?? 1e9) - (b.trending_rank ?? 1e9));
  const cols: Column<Track>[] = [
    { key: "rank", header: "Rank", cell: (t) => <span className="tabular-nums text-muted">{t.trending_rank ?? "–"}</span> },
    { key: "title", header: "Track", cell: (t) => <span><span className="block max-w-[32ch] truncate">{t.title}</span><span className="block text-meta font-normal text-muted">{t.artist}</span></span> },
    { key: "len", header: "Length", cell: (t) => <span className="tabular-nums">{mmss(t.duration_ms)}</span> },
    { key: "ads", header: "For ads", cell: (t) => (t.is_ads_eligible == null ? <span className="text-muted">Unknown</span> : t.is_ads_eligible ? "Yes" : "No") },
    { key: "open", header: "Listen", align: "right", cell: (t) => <a href={listenUrl(t)} target="_blank" rel="noreferrer" className={link}>Open<span className="sr-only"> {t.title} (new tab)</span></a> },
  ];
  const name = (id: string | null) => accounts.data!.find((a) => a.id === id)?.ig_username ?? "Unassigned";
  return (
    <div className="flex flex-col gap-4">
      <SegmentedControl label="Account" value={pick} onChange={setPick} options={[{ id: "all", label: `All ${tracks.data.length}` }, ...accounts.data.map((a) => ({ id: a.id, label: `@${a.ig_username ?? a.name} ${tracks.data!.filter((t) => t.destination_id === a.id).length}` }))]} />
      <DataTable columns={cols} rows={rows} rowKey={(t) => `${t.destination_id}-${t.audio_id}`} caption={pick === "all" ? "Saved Instagram tracks" : `Saved tracks for ${name(pick)}`}
        empty={<EmptyState icon="music" title="No saved tracks">Tracks you pick for an Instagram post are saved here per account.</EmptyState>} />
      <p className="text-meta text-muted">Searching Instagram&rsquo;s music library and picking a track happens on each post in <a href="/legacy/originals" className={link}>Flowers</a>.</p>
    </div>
  );
}

// ---- Research --------------------------------------------------------------------------------------------------------------------
const STAGE = { lead: "Lead · unverified", source_saved: "Source saved · claim not checked", claim_checked: "Claim checked" } as const;
const num = (s: string | null) => { const m = /^([\d.,]+)\s*([KM]?)$/i.exec(s ?? ""); return m ? parseFloat(m[1].replace(/,/g, "")) * ({ "": 1, K: 1e3, M: 1e6 }[m[2].toUpperCase() as "" | "K" | "M"]) : -1; };

export function ResearchView({ data, scoped, onUse }: { data: Research; scoped: (c: ResearchChannel) => boolean; onUse: () => void }) {
  const chans = data.chans.filter((c) => c.channel && scoped(c));
  const [slug, setSlug] = useState(chans[0]?.channel ?? "");
  const [kind, setKind] = useState<"launch" | "hook" | "meme" | "niche">("launch");
  const [formula, setFormula] = useState("");
  const cur = chans.find((c) => c.channel === slug) ?? chans[0];
  const items = data.by[cur?.channel ?? ""]?.items ?? [];
  const launches = items.filter((i): i is LaunchItem => i.type === "launch");
  const reels = items.filter((i): i is ReelItem => i.type === kind).sort((a, b) => num(b.shares) - num(a.shares));
  const niche = data.niche.filter((v) => cur?.destination_ids.includes(v.destination_id));
  if (!cur) return <EmptyState icon="research" title="No research for this brand">Only brands with a research folder appear here.</EmptyState>;
  const formulas = [...new Set(reels.map((r) => r.title))];
  const shownReels = kind === "hook" && formula ? reels.filter((r) => r.title === formula) : reels;
  const lib = data.by[cur.channel!]?.libraries;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        {chans.length > 1 && <SegmentedControl label="Brand" value={cur.channel!} onChange={setSlug} options={chans.map((c) => ({ id: c.channel!, label: c.name }))} />}
        <SegmentedControl label="Kind" value={kind} onChange={(k) => { setKind(k); setFormula(""); }} options={[{ id: "launch", label: `Launches ${launches.length}` }, { id: "hook", label: `Hooks ${items.filter((i) => i.type === "hook").length}` }, { id: "meme", label: `Memes ${items.filter((i) => i.type === "meme").length}` }, { id: "niche", label: `Niche ${niche.length}` }]} />
      </div>
      {kind === "launch" && (launches.length === 0 ? <EmptyState icon="research" title="No launches right now">{lib?.launches ? "The tracker keeps what is new and drops what is old." : `${cur.name} has no launch tracker.`}</EmptyState> : (
        <ul className="flex flex-col gap-3">{launches.map((l) => (
          <li key={l.id}><Card className="flex flex-col gap-2 p-4">
            <div className="flex flex-wrap items-center gap-2 text-meta"><span className="rounded-full bg-panel2 px-2.5 py-1 text-ink">{STAGE[l.credibility.stage]}</span><span className="text-muted">{l.date ? `published ${l.date} · ` : ""}seen {l.seen}</span></div>
            <a href={l.url} target="_blank" rel="noreferrer" className={cn("text-cardt text-ink underline-offset-[3px] hover:underline", focusRing)}>{l.title}<span className="sr-only"> (new tab)</span></a>
            <p className="text-body text-muted">{l.summary}</p>
            <dl className="grid gap-x-4 gap-y-1 text-body sm:grid-cols-[7rem_1fr]"><dt className="text-muted">Claim</dt><dd>{l.claim}</dd><dt className="text-muted">To confirm it</dt><dd>{l.evidence}</dd><dt className="text-muted">Hook</dt><dd>{l.hook}</dd></dl>
            <Button variant="link" className="self-start" onClick={onUse}>Use in a post</Button>
          </Card></li>))}</ul>
      ))}
      {(kind === "hook" || kind === "meme") && (
        <>
          {kind === "hook" && formulas.length > 1 && <SegmentedControl label="Formula" value={formula || "all"} onChange={(f) => setFormula(f === "all" ? "" : f)} options={[{ id: "all", label: "All formulas" }, ...formulas.map((f) => ({ id: f, label: f }))]} />}
          {shownReels.length === 0 ? <EmptyState icon="research" title={`No ${kind}s this week`}>The scout runs every Friday evening.</EmptyState> : (
            <ul className="flex flex-col gap-2">{shownReels.map((r) => (
              <li key={r.id}><Card className="flex items-start gap-4 p-3.5">
                <div className="min-w-0 flex-1"><a href={r.url} target="_blank" rel="noreferrer" className={cn("font-semibold underline-offset-[3px] hover:underline", focusRing)}>{r.title}<span className="sr-only"> (new tab)</span></a><p className="text-body text-muted">{r.summary}</p><p className="text-meta text-muted">@{r.creator} · seen {r.seen}</p></div>
                <div className="w-24 flex-none text-right"><span className="block font-semibold tabular-nums">{r.shares ?? "not shown"}</span><span className="block text-meta text-muted">shares</span><span className="block text-meta text-muted">{r.likes ?? "not shown"} likes</span></div>
                <Button variant="link" className="flex-none" onClick={onUse}>Use</Button>
              </Card></li>))}</ul>
          )}
          <p className="text-meta text-muted">Other creators&rsquo; reels, not your numbers.</p>
        </>
      )}
      {kind === "niche" && (niche.length === 0 ? <EmptyState icon="trending" title="No niche trends">Niche trends are refreshed per account in the older Research page.</EmptyState> : (
        <ul className="flex flex-col gap-2">{niche.slice(0, 20).map((v) => <li key={v.id}><Card className="flex items-center gap-4 p-3.5"><div className="min-w-0 flex-1"><a href={v.url} target="_blank" rel="noreferrer" className={cn("font-semibold underline-offset-[3px] hover:underline", focusRing)}>{v.title}<span className="sr-only"> (new tab)</span></a><p className="text-meta text-muted">{v.channel}</p></div><div className="text-right"><span className="block font-semibold tabular-nums">{Math.round(v.views_per_h).toLocaleString()}</span><span className="block text-meta text-muted">views per hour</span></div></Card></li>)}</ul>
      ))}
      {kind === "niche" && <p className="text-meta text-muted">Other creators&rsquo; videos taking off in this niche, not your numbers.</p>}
      <p className="flex items-center gap-1.5 text-meta text-muted"><Icon name="research" size={14} />{lib?.launches ? `Launches updated ${lib.launches.updated}. ` : ""}{lib?.trends ? `Hooks and memes updated ${lib.trends.updated}.` : ""}</p>
    </div>
  );
}
