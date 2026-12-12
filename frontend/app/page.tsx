"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { BrandDot, Icon } from "@/components/ds/icons";
import { Button, Card, focusRing } from "@/components/ds/primitives";
import { BarChart, KpiTile, Meter, ProgressRing, SegmentedBar } from "@/components/ds/data";
import { Skeleton } from "@/components/ds/feedback";
import { PlatformIcons, Thumb, approvable, usePostActions } from "@/components/posts/parts";
import { useShellData } from "@/components/shell/data";
import { accountHealth, approvalRate, countByStage, publishedByBrand, toPosts, weekSlots, type Health } from "@/lib/home";
import { getPublisherStatus, listDestinations, type Destination, type PublisherStatus } from "@/lib/library";
import { inScope } from "@/lib/brands";
import { cn } from "@/lib/utils";

const link = cn("text-body font-medium text-accent-text underline-offset-[3px] hover:underline", focusRing);
const BAR_TO_TAB: Record<string, string> = { Drafts: "drafts", "Needs approval": "approval", Scheduled: "scheduled", Uploaded: "published", Published: "published" };

export default function Home() {
  const { originals, error, reload, scoped, scope } = useShellData();
  const router = useRouter();
  const actions = usePostActions();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [pub, setPub] = useState<PublisherStatus | null>(null);
  const [destErr, setDestErr] = useState(false);
  useEffect(() => {
    listDestinations().then(setDests).catch(() => setDestErr(true));
    getPublisherStatus().then(setPub).catch(() => {});
  }, []);

  const posts = useMemo(() => toPosts(scoped), [scoped]);
  const waiting = posts.filter((p) => p.stage === "approval");
  const scopedDests = useMemo(() => (dests ?? []).filter((d) => inScope(scope, d.id)), [dests, scope]);
  const rate = useMemo(() => approvalRate(scoped), [scoped]);
  const slots = useMemo(() => weekSlots(scoped, scopedDests), [scoped, scopedDests]);
  const health: Health | null = dests ? accountHealth(scopedDests, pub) : null;
  const stages = countByStage(posts);
  const by = publishedByBrand(posts);

  if (originals === null && !error) return <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-44 w-full" />)}</div>;
  if (originals === null) return (
    <Card className="flex flex-col items-center gap-3 p-8 text-center"><Icon name="warning" size={22} className="text-warn" /><h2 className="text-cardt">Can&rsquo;t load your posts</h2><p className="text-body text-muted">{error}</p><Button onClick={() => void reload()}>Try again</Button></Card>
  );

  const openSlots = Math.max(slots.capacity - slots.filled, 0);
  const next: { icon: "approval" | "warning" | "calendar"; text: string; href: string; cta: string }[] = [
    ...(waiting.length ? [{ icon: "approval" as const, text: `${waiting.length} ${waiting.length === 1 ? "post is" : "posts are"} waiting for your approval.`, href: "/approval", cta: "Review" }] : []),
    ...(health && health.fix ? [{ icon: "warning" as const, text: `${health.fix} ${health.fix === 1 ? "account needs" : "accounts need"} connecting: ${health.fixNames.join(", ")}.`, href: "/legacy/channels?tab=upload", cta: "Fix" }] : []),
    ...(waiting.length && openSlots ? [{ icon: "calendar" as const, text: `${openSlots} open ${openSlots === 1 ? "slot" : "slots"} this week; approving what's waiting would fill ${Math.min(openSlots, waiting.reduce((n, p) => n + approvable(p).length, 0))}.`, href: "/calendar", cta: "See slots" }] : []),
  ].slice(0, 3);

  return (
    <div className="m-stg grid gap-4 md:grid-cols-2 lg:grid-cols-4">
      {error && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted md:col-span-2 lg:col-span-4">Can&rsquo;t reach the server, so these numbers may be out of date.</p>}

      <Card emphasis={waiting.length ? "hero" : undefined} className="flex flex-col gap-3 p-5 md:col-span-2 lg:row-span-2">
        <div className="flex items-center gap-2.5 text-meta text-muted"><span className="flex h-[30px] w-[30px] items-center justify-center rounded-[9px] bg-accent-soft text-accent-text"><Icon name="approval" size={15} /></span>Ready for your approval</div>
        <div className="text-hero font-semibold leading-none tracking-[-0.02em]">{waiting.length === 0 ? "All caught up" : <>{waiting.length} <span className="text-body font-normal text-muted">{waiting.length === 1 ? "post" : "posts"}</span></>}</div>
        {waiting.length === 0
          ? <p className="text-body text-muted">New posts show up here when Creative Studio delivers them.</p>
          : <ul className="flex list-none flex-col gap-2 p-0">
              {waiting.slice(0, 3).map((p) => (
                <li key={p.id} className="flex items-center gap-3 rounded-btn border border-line bg-panel p-2.5">
                  <Thumb row={p.rows[0]} className="h-14 w-10" />
                  <span className="min-w-0 flex-1"><span className="block truncate text-body font-medium">{p.title}</span><span className="flex items-center gap-2 text-meta text-muted">{p.brand && <BrandDot brand={p.brand} className="text-meta" />}<PlatformIcons rows={p.rows} /></span></span>
                  <Link href={`/approval?post=${p.id}`} className={cn("hidden sm:inline", link)}>Preview</Link>
                  <Button variant="primary" disabled={actions.busy || !approvable(p).length} onClick={() => actions.approve(approvable(p))} aria-label={`Approve ${p.title}`}>Approve</Button>
                </li>
              ))}
            </ul>}
        {actions.error && <p role="alert" className="text-meta text-crit">{actions.error}</p>}
        {waiting.length > 0 && <Link href="/approval" className={cn(link, "mt-auto self-start")}>Review {waiting.length} {waiting.length === 1 ? "post" : "posts"}</Link>}
      </Card>

      <KpiTile icon="published" label="Published" value={by.total} unit={by.total === 1 ? "post" : "posts"} className="md:col-span-2">
        {by.segments.length ? <SegmentedBar label="Published by brand" segments={by.segments} /> : <p className="text-meta text-muted">Nothing published yet.</p>}
      </KpiTile>

      <Card className="flex flex-col gap-2.5 p-4">
        <div className="text-meta text-muted">Approval rate</div>
        <div className="text-[30px] font-semibold leading-none tabular-nums">{rate.rate === null ? "No data" : `${Math.round(rate.rate * 100)}%`}</div>
        <Meter label="Approval rate" value={rate.rate ?? 0} max={1} />
        <div className="text-meta text-muted">{rate.approved} approved, {rate.pruned} pruned. Originals only.</div>
      </Card>

      <Card className="flex items-center gap-4 p-4">
        {dests && slots.capacity > 0
          ? <ProgressRing value={slots.filled / slots.capacity} label="Slots filled this week" />
          : <span aria-hidden className="flex h-16 w-16 items-center justify-center rounded-full bg-panel2 text-muted">{destErr ? "?" : "–"}</span>}
        <div><div className="text-cardt">Slots this week</div><div className="text-meta text-muted">{dests ? slots.capacity > 0 ? `${slots.filled} of ${slots.capacity} filled. Originals only.` : "No open slots left." : destErr ? "Couldn't load accounts." : "Loading…"}</div></div>
      </Card>

      <Card className="flex flex-col gap-3 p-4 md:col-span-2">
        <BarChart title="Content pipeline" unit="posts" onBarClick={(b) => router.push(`/content?tab=${BAR_TO_TAB[b.label]}`)}
          data={[{ label: "Drafts", value: stages.draft }, { label: "Needs approval", value: stages.approval, highlight: stages.approval > 0 }, { label: "Scheduled", value: stages.scheduled }, { label: "Uploaded", value: stages.uploaded }, { label: "Published", value: stages.published }]} />
        <p className="text-meta text-muted">Ideas aren&rsquo;t tracked yet, so they have no bar.</p>
      </Card>

      <Card className="flex flex-col gap-3 p-4">
        <div className="text-cardt">Account health</div>
        {health ? (
          <>
            <SegmentedBar label="Accounts by state" segments={[{ label: "Ready", value: health.ready, color: "var(--good)" }, { label: "Needs a fix", value: health.fix, color: "var(--crit)" }, { label: "Unknown", value: health.unknown, color: "var(--bar)" }]} />
            {health.fix > 0 && <Link href="/legacy/channels?tab=upload" className={link}>Fix {health.fix} {health.fix === 1 ? "account" : "accounts"}</Link>}
            {health.unknown > 0 && <p className="text-meta text-muted">Instagram tokens can&rsquo;t be checked from here.</p>}
          </>
        ) : <p className="text-meta text-muted">{destErr ? "Couldn't load accounts." : "Loading…"}</p>}
      </Card>

      <Card className="flex flex-col gap-3 p-4">
        <div className="text-cardt">Suggested next</div>
        {next.length === 0 ? <p className="text-body text-muted">Nothing needs you. Nice.</p> : (
          <ul className="flex list-none flex-col gap-3 p-0">
            {next.map((n) => <li key={n.text} className="flex flex-col gap-1"><span className="flex gap-2 text-body"><Icon name={n.icon} size={16} className="mt-0.5 flex-none text-muted" />{n.text}</span><Link href={n.href} className={cn(link, "ml-6")}>{n.cta}</Link></li>)}
          </ul>
        )}
      </Card>
    </div>
  );
}
