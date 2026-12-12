"use client";
import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { BrandDot, Icon, PlatformIcon, type IconName } from "@/components/ds/icons";
import { Card, focusRing } from "@/components/ds/primitives";
import { DataTable, type Column } from "@/components/ds/data";
import { EmptyState, Skeleton } from "@/components/ds/feedback";
import { useShellData } from "@/components/shell/data";
import { inScope } from "@/lib/brands";
import { getPublisherStatus, listDestinations, req, type Destination, type PublisherStatus } from "@/lib/library";
import { brandOf } from "@/lib/posts";
import { byFormula, median, statRows, type Stat, type StatRow } from "@/lib/stats";
import { cn } from "@/lib/utils";

const BARS = [30, 42, 38, 55, 48, 62, 58, 70, 64, 76, 72, 84, 80, 90];
const MIN_ACCOUNT = 3, MIN_WORKED = 10;
const na = <span className="text-muted" title="Not collected">&ndash;<span className="sr-only">Not collected</span></span>;
const n = (v: number | null, f: (x: number) => string = (x) => x.toLocaleString()) => (v === null ? na : f(v));

function Spark({ curve }: { curve: number[] | null }) {
  if (!curve || curve.length < 2) return na;
  const pts = curve.map((v, i) => `${(i / (curve.length - 1)) * 80},${22 - v * 20}`).join(" ");
  return <svg role="img" aria-label={`Retention curve: ${Math.round(curve[curve.length - 1] * 100)}% still watching at the end`} viewBox="0 0 80 24" className="h-6 w-20 text-accent-text"><polyline points={pts} fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}
const Section = ({ icon, title, children }: { icon: IconName; title: string; children: ReactNode }) => (
  <Card className="flex flex-col gap-3 p-5"><h2 className="flex items-center gap-2 text-cardt"><Icon name={icon} size={16} className="text-muted" />{title}</h2>{children}</Card>
);

export default function AnalyticsPage() {
  const { scope, originals } = useShellData();
  const [stats, setStats] = useState<Stat[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [pub, setPub] = useState<PublisherStatus | null>(null);
  useEffect(() => {
    req<Stat[]>("/api/v1/stats").then(setStats).catch((e: Error) => setErr(e.message || "Can't reach the server"));
    listDestinations().then(setDests).catch(() => setDests([]));
    getPublisherStatus().then(setPub).catch(() => {});
  }, []);

  const rows = useMemo(() => statRows(stats ?? [], originals ?? []).filter((r) => (r.destId ? inScope(scope, r.destId) : scope === "all")), [stats, originals, scope]);
  const known = useMemo(() => rows.filter((r) => r.views !== null), [rows]);
  const top = useMemo(() => [...rows].sort((a, b) => (b.views ?? -1) - (a.views ?? -1)), [rows]);
  const accounts = useMemo(() => {
    const by = new Map<string, number[]>();
    for (const r of known) if (r.destId) by.set(r.destId, [...(by.get(r.destId) ?? []), r.views!]);
    return [...by].filter(([, v]) => v.length >= MIN_ACCOUNT).map(([id, v]) => ({ id, n: v.length, median: median(v)! })).sort((a, b) => b.median - a.median);
  }, [known]);
  const formulas = useMemo(() => byFormula(known), [known]);

  const mine = (dests ?? []).filter((d) => inScope(scope, d.id));
  const yt = mine.filter((d) => d.platform === "youtube"), meta = mine.filter((d) => d.platform !== "youtube");
  const ytOn = yt.filter((d) => pub?.destinations.find((x) => x.id === d.id)?.connected).length, metaOn = meta.filter((d) => d.ig_username).length;
  const row = (icon: "youtube" | "instagram", name: string, sub: string, cta: string) => (
    <div className="flex items-center gap-3 rounded-card bg-panel p-3">
      <span className="flex h-9 w-9 flex-none items-center justify-center rounded-btn bg-panel2"><PlatformIcon platform={icon} size={18} /></span>
      <div className="min-w-0 flex-1"><p className="font-semibold">{name}</p><p className="text-meta text-muted">{sub}</p></div>
      <Link href="/channels" className={cn("m-press inline-flex min-h-8 items-center rounded-btn border border-line2 bg-card px-3 text-meta font-medium text-ink hover:bg-panel2", focusRing)}>{cta}</Link>
    </div>
  );
  const connect = (
    <Card className="flex min-w-0 flex-[2_1_320px] flex-col gap-3 p-5">
      <h2 className="text-cardt">Connect analytics</h2>
      <p className="text-body text-muted">Read-only access. Reconnect each account in Channels and its numbers appear here.</p>
      {row("youtube", "YouTube Analytics", dests ? `${ytOn} of ${yt.length} channels connected` : "Checking", ytOn === yt.length && yt.length ? "Manage" : "Reconnect")}
      {row("instagram", "Instagram Insights", dests ? `${metaOn} of ${meta.length} accounts have a token saved` : "Checking", metaOn === meta.length && meta.length ? "Manage" : "Connect")}
      <p className="flex items-start gap-2 text-meta text-muted"><Icon name="alerts" size={14} className="mt-0.5 flex-none" />Followers, watch time and daily views aren&rsquo;t collected yet. Per-post numbers are, once a post is live.</p>
    </Card>
  );
  const chart = (
    <Card className="flex min-w-0 flex-[3_1_480px] flex-col gap-4 p-5">
      <div><h2 className="text-cardt">Views across every account</h2><p className="text-body text-muted">{known.length ? "Views over time aren't collected yet, only each post's latest count. This chart fills in once they are." : "This chart fills in once analytics are connected. No numbers are shown until then."}</p></div>
      <div aria-hidden className="relative grid h-60 items-end gap-2 border-b border-line2" style={{ gridTemplateColumns: "repeat(14, minmax(0, 1fr))" }}>
        {BARS.map((h, i) => <div key={i} className="m-sk rounded-t-ctl bg-panel2" style={{ height: `${h}%` }} />)}
        <div className="absolute inset-0 flex items-center justify-center"><span className="rounded-full border border-line bg-card px-3.5 py-2 text-body font-medium shadow-ds-sm">Waiting for data</span></div>
      </div>
    </Card>
  );

  if (stats === null && !err) return <div className="flex flex-col gap-4"><Skeleton className="h-64 w-full" /><Skeleton className="h-40 w-full" /></div>;
  if (err) return <EmptyState icon="warning" title="Can't load analytics">{err}</EmptyState>;
  if (!known.length) return <div className="m-page flex flex-wrap items-start gap-5">{chart}{connect}</div>;

  const cols: Column<StatRow>[] = [
    { key: "post", header: "Post", cell: (r) => <span><span className="block max-w-[34ch] truncate">{r.title}</span>{r.formula && <span className="block text-meta font-normal text-muted">{r.formula}</span>}</span> },
    { key: "platform", header: "On", cell: (r) => <span className="inline-flex items-center gap-1.5 text-muted"><PlatformIcon platform={r.platform as "youtube" | "instagram"} size={16} /><span className="sr-only">{r.platform}</span></span> },
    { key: "views", header: "Views", align: "right", cell: (r) => <span className="tabular-nums">{n(r.views)}</span> },
    { key: "avg", header: "Avg watched", align: "right", cell: (r) => <span className="tabular-nums">{n(r.avgViewPct, (x) => `${Math.round(x)}%`)}</span> },
    { key: "saves", header: "Saves", align: "right", cell: (r) => <span className="tabular-nums">{n(r.saves)}</span> },
    { key: "skip", header: "Skipped", align: "right", cell: (r) => <span className="tabular-nums">{n(r.skipRate, (x) => `${Math.round(x)}%`)}</span> },
    { key: "curve", header: "Retention", align: "right", cell: (r) => <Spark curve={r.curve} /> },
  ];
  const peak = Math.max(1, ...formulas.map((f) => f.median));
  return (
    <div className="m-page flex flex-col gap-5">
      <Section icon="analytics" title="Top posts">
        <DataTable columns={cols} rows={top} rowKey={(r) => r.key} caption="Published posts by views" />
        <p className="text-meta text-muted">Latest counts per video. A dash means the platform hasn&rsquo;t given that number, not zero. Over 100% average watched means viewers replayed it.</p>
      </Section>
      <div className="grid gap-5 lg:grid-cols-2">
        <Section icon="channels" title="By account">
          {accounts.length === 0 ? <p className="text-body text-muted">An account appears here once it has {MIN_ACCOUNT} posts with views.</p> : (
            <ul className="flex flex-col gap-2">{accounts.map((a) => <li key={a.id} className="flex items-center gap-3 text-body"><span className="min-w-0 flex-1 truncate">{brandOf(a.id) ? <BrandDot brand={brandOf(a.id)!} /> : "Other"} <span className="text-muted">· {(dests ?? []).find((d) => d.id === a.id)?.platform}</span></span><span className="text-muted">{a.n} posts</span><span className="w-20 text-right font-semibold tabular-nums">{Math.round(a.median).toLocaleString()}</span></li>)}</ul>
          )}
          <p className="text-meta text-muted">Median views per post.</p>
        </Section>
        <Section icon="trending" title="What worked">
          {known.length < MIN_WORKED ? <p className="text-body text-muted">This appears after {MIN_WORKED} posts have views. You have {known.length}.</p> : formulas.length === 0 ? <p className="text-body text-muted">No hook formula has 2 posts yet, so none can be compared.</p> : (
            <ul className="flex flex-col gap-2">{formulas.map((f) => <li key={f.formula} className="grid grid-cols-[minmax(0,1fr)_96px_56px] items-center gap-3 text-body"><span className="truncate">{f.formula} <span className="text-meta text-muted">· {f.n} posts</span></span><span className="h-2 overflow-hidden rounded-full bg-panel2"><span className="m-gx block h-2 rounded-full bg-accent" style={{ width: `${(f.median / peak) * 100}%` }} /></span><span className="text-right font-semibold tabular-nums">{Math.round(f.median).toLocaleString()}</span></li>)}</ul>
          )}
          <p className="text-meta text-muted">Median views by hook formula, with the post count behind each.</p>
        </Section>
      </div>
      <div className="flex flex-wrap items-start gap-5">{chart}{connect}</div>
    </div>
  );
}
