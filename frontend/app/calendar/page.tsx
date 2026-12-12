"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BRANDS, BrandDot, Icon } from "@/components/ds/icons";
import { Button, Card, focusRing } from "@/components/ds/primitives";
import { Meter } from "@/components/ds/data";
import { EmptyState, Skeleton } from "@/components/ds/feedback";
import { useShellData } from "@/components/shell/data";
import { useShellUi } from "@/components/shell/ui";
import { BRAND_DESTINATIONS, inScope } from "@/lib/brands";
import { OTHER, buildGrid, calItems, localParts, weekDates, type CalStatus, type Chip } from "@/lib/calendar";
import { listDestinations, type Destination } from "@/lib/library";
import { listPetalSlots } from "@/lib/originals";
import { brandOf } from "@/lib/posts";
import { cn } from "@/lib/utils";

type Petals = { key: string; rows: Awaited<ReturnType<typeof listPetalSlots>> };
const STATE: Partial<Record<CalStatus, { label: string; icon: "published" | "uploaded" | "warning"; tint: string }>> = {
  published: { label: "Posted", icon: "published", tint: "text-good" },
  uploading: { label: "Uploading", icon: "uploaded", tint: "text-accent-text" },
  failed: { label: "Needs a fix", icon: "warning", tint: "text-warn" },
};
const short = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
const dayName = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" });
const link = cn("text-accent-text underline-offset-[3px] hover:underline", focusRing);

export default function CalendarPage() {
  const { originals, error, reload, scoped, scope } = useShellData();
  const { openCreate } = useShellUi();
  const [dests, setDests] = useState<Destination[] | null>(null);
  const [destErr, setDestErr] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [petals, setPetals] = useState<Petals | null>(null);
  const [petalErr, setPetalErr] = useState(false);
  const [retry, setRetry] = useState(0);

  const scopedDests = useMemo(() => (dests ?? []).filter((d) => inScope(scope, d.id)), [dests, scope]);
  // ponytail: one zone for the whole grid (the first account's). Slots are stored per account, so a mixed-zone setup would need a column per zone.
  const tz = scopedDests[0]?.timezone ?? "Asia/Kolkata";
  const [today, nowTime] = useMemo(() => localParts(new Date(), tz), [tz]);
  const nowKey = `${today} ${nowTime}`;
  const days = useMemo(() => weekDates(today, offset), [today, offset]);
  const since = days[0], until = weekDates(today, offset + 1)[0], key = `${since}/${until}`;

  useEffect(() => {
    listDestinations().then(setDests).catch((e: Error) => setDestErr(e.message || "Can't reach the server"));
  }, [retry]);
  useEffect(() => {
    listPetalSlots(since, until).then((rows) => { setPetals({ key, rows }); setPetalErr(false); }).catch(() => setPetalErr(true));
  }, [since, until, key, retry]);

  const grid = useMemo(() => {
    const rows = (petals?.key === key ? petals.rows : []).filter((p) => inScope(scope, p.destination_id));
    return buildGrid(calItems(scoped, rows, dests ?? []), scopedDests, days, nowKey);
  }, [scoped, petals, key, dests, scopedDests, days, nowKey, scope]);

  const again = () => { void reload(); setRetry((n) => n + 1); };
  if ((originals === null && !error) || (dests === null && !destErr)) return <div className="flex flex-col gap-3"><Skeleton className="h-8 w-2/3" /><Skeleton className="h-[480px] w-full" /></div>;
  if (originals === null || dests === null) return <EmptyState icon="warning" title="Can't load the calendar" action={<Button onClick={again}>Try again</Button>}>{error ?? destErr}</EmptyState>;
  if (!scopedDests.some((d) => d.allow_original)) return <EmptyState icon="calendar" title="No account takes posts yet" action={<Link href="/automations" className={link}>Choose accounts in Automations</Link>}>Turn an account on in Automations and its posting slots appear here.</EmptyState>;

  const takers = scopedDests.filter((d) => d.allow_original);
  const same = takers.every((d) => d.slots === takers[0].slots);
  const brands = BRANDS.filter((b) => takers.some((d) => BRAND_DESTINATIONS[b.id].includes(d.id)));
  const waiting = scoped.filter((r) => r.status === "awaiting_approval").length;
  const chipMeta = (c: Chip) => {
    const ds = c.destIds.map((id) => dests.find((d) => d.id === id)).filter((d): d is Destination => !!d);
    return `${BRANDS.find((b) => b.id === brandOf(c.destIds[0]))?.name ?? "Other"} · ${[...new Set(ds.map((d) => d.platform))].join(" + ")}`;
  };

  return (
    <div className="m-page flex flex-col gap-4">
      {(error || petalErr) && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted">{petalErr ? "Can't load clips that hold slots, so those slots may show as open." : "Can't reach the server, so this may be out of date."} <button type="button" onClick={again} className={cn(link, "underline")}>Try again</button></p>}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => setOffset((n) => n - 1)}>Previous week</Button>
          <Button disabled={offset === 0} onClick={() => setOffset(0)}>This week</Button>
          <Button onClick={() => setOffset((n) => n + 1)}>Next week</Button>
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-meta text-muted md:ml-auto">{brands.map((b) => <li key={b.id}><BrandDot brand={b.id} /></li>)}</ul>
        <p className="basis-full text-body text-muted" aria-live="polite">
          Week of {short(days[0])}–{short(days[6])} · {same ? `every account posts at ${takers[0].slots.split(",").join(" and ")}` : "each account posts on its own schedule"} ({tz.split("/").pop()?.replace("_", " ")} time)
        </p>
      </div>

      <Card className="overflow-x-auto p-3">
        <div className="grid gap-2 md:min-w-[860px] md:grid-cols-[64px_repeat(7,minmax(0,1fr))] md:[grid-template-rows:auto_repeat(var(--n),minmax(104px,auto))]" style={{ ["--n" as string]: grid.times.length }}>
          <div aria-hidden className="hidden md:grid md:row-span-full md:grid-rows-subgrid">
            <span />
            {grid.times.map((t) => <span key={t} className="flex items-start gap-1.5 pt-2.5 text-body text-muted"><Icon name="scheduled" size={13} className="mt-1" />{t === OTHER ? "Other" : t}</span>)}
          </div>
          {days.map((date, di) => {
            const isToday = date === today, f = grid.day[di];
            return (
              <section key={date} aria-label={`${dayName(date)} ${short(date)}`} className="grid gap-2 md:row-span-full md:grid-rows-subgrid">
                <div className={cn("rounded-ctl p-2", isToday && "bg-accent-soft")} aria-current={isToday ? "date" : undefined}>
                  <span className="flex items-baseline gap-1.5"><span className="font-semibold text-ink">{dayName(date)}</span><span className="text-meta text-muted">{short(date)}</span></span>
                  <div className="mt-2"><Meter value={f.filled} max={f.total || 1} label={`${dayName(date)}: ${f.filled} of ${f.total} slots filled`} /></div>
                  <span className="mt-1 block text-meta text-muted">{f.filled} of {f.total} filled</span>
                </div>
                {grid.times.map((time) => {
                  const c = grid.cells.get(`${date} ${time}`)!;
                  const open = Math.max(c.cap - c.used, 0);
                  return (
                    <div key={time} className={cn("group relative flex flex-col gap-1.5 rounded-btn border p-2", c.past ? "border-transparent bg-bg" : "border-line bg-panel")}>
                      <span className="flex items-center justify-between text-meta text-muted"><span className="md:hidden">{time === OTHER ? "Other" : time}</span>{c.past ? <span className="ml-auto">Passed</span> : c.cap > 0 && <span className="ml-auto">{open} of {c.cap} open</span>}</span>
                      {c.chips.map((ch) => {
                        const st = STATE[ch.status];
                        const body = (
                          <>
                            <span className="line-clamp-2 block font-medium">{ch.title}</span>
                            <span className="block text-meta text-muted">{time === OTHER ? `${ch.time} · ` : ""}{ch.kind === "clip" ? "Clip · " : ""}{chipMeta(ch)}</span>
                            {st && <span className="mt-0.5 inline-flex items-center gap-1 text-meta text-ink"><Icon name={st.icon} size={12} className={st.tint} />{st.label}</span>}
                          </>
                        );
                        return (
                          <Link key={ch.key} href={ch.postId ? `/content?post=${encodeURIComponent(ch.postId)}` : "/legacy/petals"}
                            className={cn("block rounded-ctl border-l-[3px] bg-panel2 px-2 py-1.5 text-body leading-snug", focusRing)}
                            style={{ borderLeftColor: BRANDS.find((b) => b.id === brandOf(ch.destIds[0]))?.color ?? "var(--bar)" }}>{body}</Link>
                        );
                      })}
                      {!c.past && open > 0 && (
                        <Button onClick={openCreate} icon="create" aria-label={`Create a post for ${dayName(date)} ${short(date)} at ${time}`}
                          className="mt-auto min-h-8 px-2 text-meta opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">Create</Button>
                      )}
                    </div>
                  );
                })}
              </section>
            );
          })}
        </div>
      </Card>
      <p className="flex items-center gap-2 text-meta text-muted"><Icon name="alerts" size={14} />Approving a post puts it in each account&rsquo;s next open slot, so Create opens the same New post dialog from any slot.{waiting > 0 && <> {waiting} {waiting === 1 ? "post is" : "posts are"} <Link href="/approval" className={link}>waiting for approval</Link>.</>}</p>
    </div>
  );
}
