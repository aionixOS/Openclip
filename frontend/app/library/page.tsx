"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, type ReactNode } from "react";
import { BRANDS, Icon, type IconName } from "@/components/ds/icons";
import { Card, focusRing } from "@/components/ds/primitives";
import { TabPanel, Tabs } from "@/components/ds/controls";
import { SegmentedBar } from "@/components/ds/data";
import { Skeleton } from "@/components/ds/feedback";
import { useShellData } from "@/components/shell/data";
import { useShellUi } from "@/components/shell/ui";
import { BRAND_DESTINATIONS, inScope } from "@/lib/brands";
import { cn } from "@/lib/utils";
import { CarouselStyles, Chip, Music, ReelStyles, ResearchView, Templates, loaders, useLoad } from "./views";

const TABS = ["overview", "research", "reels", "carousels", "templates", "music"] as const;
type Tab = (typeof TABS)[number];
const LABEL: Record<Tab, string> = { overview: "Overview", research: "Research", reels: "Reel styles", carousels: "Carousel styles", templates: "Templates", music: "Music" };

function Tile({ icon, title, sub, tab, children }: { icon: IconName; title: string; sub: string; tab: Tab; children: ReactNode }) {
  return (
    <Card as="article" className="flex flex-col gap-3.5 p-5">
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 flex-none items-center justify-center rounded-card bg-panel2"><Icon name={icon} size={18} /></span>
        <div className="min-w-0 flex-1"><h2 className="text-cardt">{title}</h2><p className="text-meta text-muted">{sub}</p></div>
      </div>
      {children}
      <Link href={`/library?tab=${tab}`} className={cn("mt-auto self-start text-body font-medium text-accent-text underline-offset-[3px] hover:underline", focusRing)}>Open {title.toLowerCase()}</Link>
    </Card>
  );
}
const wait = <Skeleton className="h-16 w-full" />;
const note = (t: string) => <p className="text-body text-muted">{t}</p>;

function LibraryPage() {
  const router = useRouter();
  const params = useSearchParams();
  const { scope } = useShellData();
  const { openCreate } = useShellUi();
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && TABS.includes(raw) ? raw : "overview";
  const setTab = (t: Tab) => router.replace(t === "overview" ? "/library" : `/library?tab=${t}`, { scroll: false });

  const research = useLoad(loaders.research), reels = useLoad(loaders.reels), posts = useLoad(loaders.posts), cs = useLoad(loaders.cs), accounts = useLoad(loaders.accounts), tracks = useLoad(loaders.tracks);
  const mine = (c: { destination_ids: string[] }) => scope === "all" || c.destination_ids.some((id) => inScope(scope, id));

  const r = research.data;
  const items = r ? Object.entries(r.by).filter(([slug]) => { const c = r.chans.find((x) => x.channel === slug); return c && mine(c); }).flatMap(([, v]) => v.items) : [];
  const counts = { launches: items.filter((i) => i.type === "launch").length, hooks: items.filter((i) => i.type === "hook").length, memes: items.filter((i) => i.type === "meme").length, niche: r ? r.niche.filter((v) => scope === "all" || inScope(scope, v.destination_id)).length : 0 };
  const perAccount = (accounts.data ?? []).filter((a) => inScope(scope, a.id)).map((a) => ({ a, n: (tracks.data ?? []).filter((t) => t.destination_id === a.id).length }));
  const top = Math.max(1, ...perAccount.map((x) => x.n));
  const brandColor = (id: string) => BRANDS.find((b) => BRAND_DESTINATIONS[b.id].includes(id))?.color ?? "var(--bar)";

  const tabs = TABS.map((t) => ({ id: t, label: LABEL[t] }));
  return (
    <div className="m-page flex flex-col gap-4">
      <Tabs tabs={tabs} value={tab} onChange={setTab} label="Library sections" idBase="library" />
      <TabPanel idBase="library" id={tab} active>
        {tab === "overview" && (
          <div className="m-stg grid gap-4 sm:grid-cols-[repeat(auto-fill,minmax(300px,1fr))]">
            <Tile icon="research" title="Research" sub={r ? "Launches, hooks, memes and niche trends" : "Loading"} tab="research">
              {research.error ? note("Can't load research.") : !r ? wait : <SegmentedBar label="Research items" segments={[{ label: "Launches", value: counts.launches, color: "var(--b1)" }, { label: "Hooks", value: counts.hooks, color: "var(--b2)" }, { label: "Memes", value: counts.memes, color: "var(--b3)" }, { label: "Niche", value: counts.niche, color: "var(--b4)" }]} />}
            </Tile>
            <Tile icon="reel" title="Reel styles" sub={reels.data?.benchmarksChecked ? `Benchmarks checked ${reels.data.benchmarksChecked}` : "How a reel looks and moves"} tab="reels">
              {reels.error ? note("Can't load reel styles.") : !reels.data ? wait : <><p className="text-hero font-semibold leading-none">{reels.data.styles.length}</p><ul className="flex flex-wrap gap-1.5">{reels.data.styles.slice(0, 4).map((s) => <Chip key={s.id}>{s.name}</Chip>)}{reels.data.styles.length > 4 && <Chip>+{reels.data.styles.length - 4}</Chip>}</ul></>}
            </Tile>
            <Tile icon="carousel" title="Carousel styles" sub="Each brand rotates so no look repeats" tab="carousels">
              {posts.error ? note("Can't load carousel styles.") : !posts.data ? wait : <><p className="text-hero font-semibold leading-none">{posts.data.styles.length}</p><ul className="flex flex-wrap gap-1.5">{posts.data.styles.slice(0, 5).map((s) => <Chip key={s.id}>{s.name}</Chip>)}{posts.data.styles.length > 5 && <Chip>+{posts.data.styles.length - 5}</Chip>}</ul></>}
            </Tile>
            <Tile icon="reel" title="Creative Studio templates" sub="Short-form, ready to start" tab="templates">
              {cs.error ? note("Can't load templates.") : !cs.data ? wait : !cs.data.available ? note("Creative Studio isn't reachable right now.") : <ul className="flex flex-col gap-1.5 text-body">{cs.data.templates.items.slice(0, 3).map((t) => <li key={t.id} className="flex justify-between gap-2"><span className="truncate">{t.name}</span><span className="flex-none text-muted">{t.durationS} s · {t.shots} shots</span></li>)}{cs.data.templates.items.length === 0 && note("No templates yet.")}</ul>}
            </Tile>
            <Tile icon="music" title="Music" sub="Saved Instagram tracks per account" tab="music">
              {accounts.error || tracks.error ? note("Can't load music.") : !accounts.data || !tracks.data ? wait : perAccount.length === 0 ? note("No Instagram accounts connected.") : (
                <ul className="flex flex-col gap-2 text-body">{perAccount.map(({ a, n }) => (
                  <li key={a.id} className="grid grid-cols-[minmax(0,130px)_1fr_28px] items-center gap-2.5"><span className="truncate">@{a.ig_username ?? a.name}</span><span className="h-2 overflow-hidden rounded-full bg-panel2"><span className="m-gx block h-2 rounded-full" style={{ width: `${(n / top) * 100}%`, background: brandColor(a.id) }} /></span><span className="text-right tabular-nums">{n}</span></li>))}</ul>
              )}
            </Tile>
          </div>
        )}
        {tab === "research" && (research.error ? note(research.error) : !r ? <Skeleton className="h-64 w-full" /> : <ResearchView data={r} scoped={mine} onUse={openCreate} />)}
        {tab === "reels" && <ReelStyles onUse={openCreate} />}
        {tab === "carousels" && <CarouselStyles onUse={openCreate} />}
        {tab === "templates" && <Templates onUse={openCreate} />}
        {tab === "music" && <Music />}
      </TabPanel>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<Skeleton className="h-64 w-full" />}><LibraryPage /></Suspense>;
}
