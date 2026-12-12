"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { BrandDot, Icon, PlatformIcon } from "@/components/ds/icons";
import { Button, Card, Switch, focusRing } from "@/components/ds/primitives";
import { SegmentedBar } from "@/components/ds/data";
import { EmptyState, Skeleton, useToast } from "@/components/ds/feedback";
import { useShellData } from "@/components/shell/data";
import { inScope } from "@/lib/brands";
import { accountHealth } from "@/lib/home";
import { getPublisherStatus, listDestinations, updateDestination, type Destination, type PublisherStatus } from "@/lib/library";
import { setDestinationOriginals } from "@/lib/originals";
import { brandOf } from "@/lib/posts";
import { cn } from "@/lib/utils";

// An account's mode is its upload strategy. Only "originals" is current: the two clip modes stopped making new clips with the clip pipeline.
const MODE: Record<string, string> = { originals: "Originals", streamer: "Streamer clips", chilled: "Chilled clips" };
const retired = (d: Destination) => d.strategy !== "originals";
const handle = (d: Destination) => (d.ig_username ? `@${d.ig_username}` : d.yt_channel_title || d.name);
const link = cn("text-accent-text underline-offset-[3px] hover:underline", focusRing);
const CONN = { ready: ["published", "text-good", "Connected"], fix: ["warning", "text-warn", "Not connected"], unknown: ["alerts", "text-muted", "Connection unknown"] } as const;

export default function AutomationsPage() {
  const { scope } = useShellData();
  const toast = useToast();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [pub, setPub] = useState<PublisherStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => {
    listDestinations().then((d) => { setDests(d); setErr(null); }).catch((e: Error) => setErr(e.message || "Can't reach the server"));
    getPublisherStatus().then(setPub).catch(() => {});
  }, []);
  useEffect(load, [load]);

  const mine = useMemo(() => (dests ?? []).filter((d) => inScope(scope, d.id)), [dests, scope]);
  const patch = (id: string, p: Partial<Destination>) => setDests((l) => l && l.map((d) => (d.id === id ? { ...d, ...p } : d)));
  const fail = (e: unknown) => toast(`Couldn't save: ${e instanceof Error ? e.message : "something went wrong"}`);

  // Both changes flip at once, roll back if the save fails, and Undo puts the old value back.
  const setAccepts = async (d: Destination, on: boolean) => {
    setBusy(d.id); patch(d.id, { allow_original: +on });
    try {
      await setDestinationOriginals(d.id, on, !!d.monetised);
      toast(`${handle(d)} ${on ? "takes" : "no longer takes"} posts`, { undo: () => { patch(d.id, { allow_original: +!on }); setDestinationOriginals(d.id, !on, !!d.monetised).catch(fail); } });
    } catch (e) { patch(d.id, { allow_original: d.allow_original }); fail(e); }
    setBusy(null);
  };
  const switchToOriginals = async (list: Destination[]) => {
    setBusy("modes");
    const done: Destination[] = [];
    for (const d of list) {
      try { patch(d.id, { strategy: "originals" }); await updateDestination({ ...d, strategy: "originals" }); done.push(d); }
      catch (e) { patch(d.id, { strategy: d.strategy }); fail(e); }
    }
    if (done.length) toast(done.length === 1 ? `${handle(done[0])} now uses originals` : `${done.length} accounts now use originals`, {
      undo: async () => { for (const d of done) { patch(d.id, { strategy: d.strategy }); await updateDestination(d).catch(fail); } },
    });
    setBusy(null);
  };

  if (dests === null && !err) return <div className="grid gap-4 md:grid-cols-2"><Skeleton className="h-28 w-full" /><Skeleton className="h-28 w-full" /><Skeleton className="h-36 w-full" /><Skeleton className="h-36 w-full" /></div>;
  if (dests === null) return <EmptyState icon="warning" title="Can't load your accounts" action={<Button onClick={load}>Try again</Button>}>{err}</EmptyState>;
  if (!mine.length) return <EmptyState icon="channels" title="No accounts yet" action={<Link href="/channels" className={link}>Connect an account</Link>}>Connect a YouTube or Instagram account and its automation settings appear here.</EmptyState>;

  const health = accountHealth(mine, pub);
  const old = mine.filter(retired);
  return (
    <div className="m-page m-stg flex flex-col gap-4">
      {err && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted">Can&rsquo;t reach the server, so this may be out of date. <button type="button" onClick={load} className={cn(link, "underline")}>Try again</button></p>}
      <section className="grid gap-4 md:grid-cols-2">
        <Card className="flex items-start gap-4 p-5">
          <span className="flex h-11 w-11 flex-none items-center justify-center rounded-card bg-accent-soft text-accent-text"><Icon name="nightly" size={20} /></span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2"><h2 className="text-cardt">Nightly drafting</h2><span className="rounded-full bg-panel2 px-2.5 py-1 text-meta text-ink">Set up outside Content Garden</span></div>
            <p className="mt-1 text-body text-muted">Drafts come from Claude scheduled tasks on this Mac, not from this app, so there is no switch here and no run time to show. The Mac must be awake for them, and for posting. Nothing publishes until you approve it.</p>
          </div>
        </Card>
        <Card className="flex flex-col gap-3 p-5">
          <div className="flex items-center gap-2"><h2 className="flex-1 text-cardt">Account health</h2><span className="text-meta text-muted">{mine.length} {mine.length === 1 ? "account" : "accounts"}</span></div>
          <SegmentedBar label="Accounts by connection" segments={[{ label: "Ready", value: health.ready, color: "var(--good)" }, { label: "Needs a fix", value: health.fix, color: "var(--crit)" }, { label: "Unknown", value: health.unknown, color: "var(--bar)" }]} />
          <div className="flex flex-wrap items-center gap-3 text-meta text-muted">
            <span>{old.length === 0 ? "Every account uses originals." : `${old.length} still ${old.length === 1 ? "uses" : "use"} a clip mode.`}</span>
            {old.length > 0 && <Button variant="primary" className="ml-auto min-h-8 px-3 text-meta" disabled={busy !== null} onClick={() => void switchToOriginals(old)}>Use originals for all {old.length}</Button>}
          </div>
        </Card>
      </section>

      <section aria-label="Accounts" className="grid gap-3 sm:grid-cols-[repeat(auto-fill,minmax(320px,1fr))]">
        {mine.map((d) => {
          const h = accountHealth([d], pub), state = h.ready ? "ready" : h.fix ? "fix" : "unknown";
          const [icon, tint, conn] = CONN[state];
          const brand = brandOf(d.id);
          return (
            <Card key={d.id} as="article" className="flex flex-col gap-3 p-4">
              <div className="flex items-center gap-3">
                <span className="flex h-9 w-9 flex-none items-center justify-center rounded-btn bg-panel2"><PlatformIcon platform={d.platform} size={18} /></span>
                <div className="min-w-0 flex-1"><h3 className="truncate font-semibold">{handle(d)}</h3><p className="text-meta text-muted">{brand ? <BrandDot brand={brand} /> : "Other"} · {d.platform}</p></div>
                <Switch checked={!!d.allow_original} disabled={busy === d.id} onChange={(v) => void setAccepts(d, v)} label={`${handle(d)} takes posts`} />
              </div>
              <ul className="flex flex-wrap gap-1.5 text-meta">
                <li className="inline-flex items-center gap-1.5 rounded-full bg-panel2 px-2.5 py-1 text-ink"><Icon name={retired(d) ? "warning" : "check"} size={13} className={retired(d) ? "text-warn" : "text-good"} />{MODE[d.strategy] ?? d.strategy}</li>
                <li className="inline-flex items-center gap-1.5 rounded-full bg-panel2 px-2.5 py-1 text-muted"><Icon name="scheduled" size={13} />{d.slots.split(",").join(" · ")}</li>
                <li className="inline-flex items-center gap-1.5 rounded-full bg-panel2 px-2.5 py-1 text-muted"><Icon name="approval" size={13} />Needs approval</li>
                <li className="inline-flex items-center gap-1.5 rounded-full bg-panel2 px-2.5 py-1 text-ink"><Icon name={icon} size={13} className={tint} />{conn}</li>
              </ul>
              {!d.allow_original && <p className="text-meta text-muted">Off: new posts skip this account.</p>}
              {retired(d) && (
                <div className="m-fade flex items-center gap-3 rounded-btn bg-panel2 p-2.5 text-body">
                  <Icon name="warning" size={16} className="flex-none text-warn" />
                  <span className="flex-1">{MODE[d.strategy] ?? d.strategy} no longer makes new clips. This account still takes originals.</span>
                  <Button variant="primary" className="min-h-8 whitespace-nowrap px-3 text-meta" disabled={busy !== null} onClick={() => void switchToOriginals([d])}>Use originals</Button>
                </div>
              )}
            </Card>
          );
        })}
      </section>
      <p className="text-meta text-muted">Account on or off decides whether new posts are made for it. Posting slots and connections are set in <Link href="/channels" className={link}>Channels</Link>.</p>
    </div>
  );
}
