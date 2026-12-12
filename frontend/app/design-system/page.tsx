"use client";
import { useState } from "react";
import { BarChart, DataTable, KpiTile, Meter, ProgressRing, SegmentedBar } from "@/components/ds/data";
import { Dialog, EmptyState, Skeleton, useToast } from "@/components/ds/feedback";
import { BRANDS, BrandDot, ICON_NAMES, Icon, PlatformIcon } from "@/components/ds/icons";
import { Button, Card, IconButton, STATUS, StatusPill, Switch, Tooltip, type StatusKey } from "@/components/ds/primitives";
import { SegmentedControl, TabPanel, Tabs } from "@/components/ds/controls";
import { ThemeToggle } from "@/components/ds/theme";

const TOKENS: [string, string][] = [
  ["bg", "App plane"], ["panel", "Main area"], ["card", "Surfaces"], ["panel2", "Wells, hover"], ["line", "Hairlines"], ["line2", "Strong lines"],
  ["text", "Primary ink"], ["muted", "Secondary ink (AA)"], ["accent", "The one action"], ["accent-text", "Accent as text"], ["bar", "De-emphasised data"], ["thumb", "Media placeholders"],
  ["b1", "Golden Geeks"], ["b2", "Okapi Gamer"], ["b3", "The Aware One"], ["b4", "Chilled Clips"], ["good", "Status + icon"], ["warn", "Status + icon"], ["crit", "Status + icon"],
];
const H = ({ children }: { children: string }) => <h2 className="text-cardt">{children}</h2>;

// Sample rows exist only to exercise the components in this sandbox. Real screens must never ship sample numbers.
const POSTS = [
  { id: "1", title: "Sample post one", brand: "gg" as const, to: ["youtube", "instagram"] as const, status: "approval" as StatusKey },
  { id: "2", title: "Sample post two", brand: "ok" as const, to: ["instagram"] as const, status: "scheduled" as StatusKey },
  { id: "3", title: "Sample post three", brand: "cc" as const, to: ["youtube"] as const, status: "published" as StatusKey },
];

export default function DesignSystem() {
  const toast = useToast();
  const [tab, setTab] = useState<"all" | "approval" | "scheduled">("all");
  const [seg, setSeg] = useState<"week" | "month">("week");
  const [on, setOn] = useState(true);
  const [open, setOpen] = useState(false);
  const [replay, setReplay] = useState(0);

  return (
    <div className="m-page mx-auto flex max-w-[1200px] flex-col gap-10 px-6 py-10 sm:px-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-meta text-muted">Content Garden Studio · Phase 1 sandbox</p>
          <h1 className="text-page">Design system</h1>
          <p className="mt-1 max-w-xl text-body text-muted">One font, warm greys, one indigo accent for the thing to act on. Brand colours mark identity only, always beside a name. Status colours always come with an icon and a word. Sample values on this page exist only to exercise components.</p>
        </div>
        <ThemeToggle />
      </header>

      <section className="flex flex-col gap-3" aria-labelledby="h-colour">
        <H>Colour tokens</H><span id="h-colour" className="sr-only">Colour tokens</span>
        <ul className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          {TOKENS.map(([t, role]) => (
            <li key={t} className="overflow-hidden rounded-card border border-line bg-panel">
              <div className="h-12 border-b border-line" style={{ background: `var(--${t})` }} />
              <div className="px-3 py-2"><div className="text-meta font-semibold">--{t}</div><div className="text-meta text-muted">{role}</div></div>
            </li>
          ))}
        </ul>
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <div className="flex flex-col gap-3">
          <H>Type · Inter, five steps</H>
          <Card className="flex flex-col gap-3.5 p-5">
            <div className="flex items-baseline gap-4"><span className="w-24 text-meta text-muted">Hero 32/600</span><span className="text-hero">11 posts</span></div>
            <div className="flex items-baseline gap-4"><span className="w-24 text-meta text-muted">Page 26/600</span><span className="text-page">2 posts are ready</span></div>
            <div className="flex items-baseline gap-4"><span className="w-24 text-meta text-muted">Card 15/600</span><span className="text-cardt">Content pipeline</span></div>
            <div className="flex items-baseline gap-4"><span className="w-24 text-meta text-muted">Body 14/400</span><span className="text-body">Every post waits for your approval.</span></div>
            <div className="flex items-baseline gap-4"><span className="w-24 text-meta text-muted">Meta 12.5/400</span><span className="text-meta text-muted">Golden Geeks · YouTube + Instagram</span></div>
          </Card>
        </div>
        <div className="flex flex-col gap-3">
          <H>Spacing · radius · elevation</H>
          <Card className="flex flex-col gap-4 p-5">
            <div className="flex items-end gap-3">{[1, 2, 3, 4, 5, 7, 10].map((n) => <div key={n} className="flex flex-col items-center gap-1.5"><span className="block rounded-[3px] bg-accent" style={{ width: n * 4, height: n * 4 }} /><span className="text-meta text-muted">{n * 4}</span></div>)}</div>
            <div className="grid grid-cols-4 gap-3 text-center text-meta text-muted">
              <div className="flex h-14 items-center justify-center rounded-ctl bg-panel2">8 · controls</div>
              <div className="flex h-14 items-center justify-center rounded-btn bg-panel2">10 · buttons</div>
              <div className="flex h-14 items-center justify-center rounded-card border border-line bg-card shadow-ds-sm">16 · cards</div>
              <div className="flex h-14 items-center justify-center rounded-dlg bg-card shadow-ds">16 · dialogs</div>
            </div>
          </Card>
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <H>Icons · 24 grid, 1.75 stroke, round caps, one meaning each</H>
        <ul className="grid grid-cols-4 gap-2.5 sm:grid-cols-8 lg:grid-cols-12">
          {ICON_NAMES.map((n) => <li key={n} className="flex flex-col items-center gap-2 rounded-card border border-line bg-panel px-1.5 pb-2.5 pt-3.5"><Icon name={n} size={20} /><span className="text-center text-[11.5px] text-muted">{n}</span></li>)}
        </ul>
      </section>

      <section className="flex flex-col gap-4">
        <H>Controls</H>
        <Card className="flex flex-col gap-5 p-5">
          <div className="flex flex-wrap items-center gap-2.5">
            <Button variant="primary" icon="check">Primary</Button>
            <Button>Secondary</Button>
            <Button variant="link">Text link</Button>
            <IconButton icon="alerts" aria-label="Notifications" />
            <Button variant="primary" disabled>Disabled</Button>
            <Switch checked={on} onChange={setOn} label="Example switch" />
            <Switch checked={false} onChange={() => {}} label="Example switch, off" />
            <Tooltip label="Tooltips open on hover and on keyboard focus"><Button icon="idea">Hover or focus me</Button></Tooltip>
          </div>
          <div className="flex flex-wrap items-center gap-6">
            <SegmentedControl label="Range" value={seg} onChange={setSeg} options={[{ id: "week", label: "Week" }, { id: "month", label: "Month" }]} />
            <div className="flex flex-wrap gap-2">{(Object.keys(STATUS) as StatusKey[]).map((s) => <StatusPill key={s} status={s} />)}</div>
          </div>
          <div className="flex flex-wrap items-center gap-5">
            {POSTS[0].to.map((p) => <PlatformIcon key={p} platform={p} />)}<PlatformIcon platform="threads" />
            {BRANDS.map((b) => <BrandDot key={b.id} brand={b.id} />)}
          </div>
          <div>
            <Tabs idBase="demo" label="Content status" value={tab} onChange={setTab} tabs={[{ id: "all", label: "All", count: 3 }, { id: "approval", label: "Needs approval", count: 1 }, { id: "scheduled", label: "Scheduled", count: 1 }]} />
            {(["all", "approval", "scheduled"] as const).map((t) => <TabPanel key={t} idBase="demo" id={t} active={tab === t}><p className="py-3 text-body text-muted">Panel for “{t}”.</p></TabPanel>)}
          </div>
        </Card>
      </section>

      <section className="flex flex-col gap-4">
        <div className="flex items-center justify-between"><H>Tiles and charts</H><Button icon="automations" onClick={() => setReplay((n) => n + 1)}>Replay motion</Button></div>
        <div key={replay} className="m-stg grid gap-4 md:grid-cols-2 lg:grid-cols-4">
          <KpiTile emphasis icon="approval" label="KPI tile" value={2} unit="posts" action={<Button variant="link" className="self-start">Review</Button>}>
            <Meter label="Share of the week's slots filled" value={52} max={100} emphasis />
          </KpiTile>
          <KpiTile icon="published" label="Published" value={11} unit="posts">
            <SegmentedBar label="Published by brand" segments={[{ label: "Golden Geeks", value: 5, color: "var(--b1)" }, { label: "Okapi Gamer", value: 4, color: "var(--b2)" }, { label: "Chilled Clips", value: 2, color: "var(--b4)" }]} />
          </KpiTile>
          <Card className="flex items-center gap-4 p-4"><ProgressRing value={0.64} label="Approval rate" /><div><div className="text-cardt">Progress ring</div><div className="text-meta text-muted">Sweeps in 1 s</div></div></Card>
          <Card className="flex flex-col gap-3 p-4"><div className="text-cardt">Meter</div><Meter label="Approval rate" value={47} max={100} /><div className="text-meta text-muted">Grey unless it needs action</div></Card>
        </div>
        <Card className="p-5">
          <BarChart title="Content pipeline" unit="posts" onBarClick={(b) => toast(`Filter Content by “${b.label}”`)} data={[
            { label: "Ideas", value: 3 }, { label: "Drafts", value: 5 }, { label: "Needs approval", value: 2, highlight: true }, { label: "Scheduled", value: 4 }, { label: "Uploaded", value: 1 }, { label: "Published", value: 11 },
          ]} />
        </Card>
      </section>

      <section className="flex flex-col gap-4">
        <H>Table, empty and loading states</H>
        <DataTable caption="Posts" rows={POSTS} rowKey={(r) => r.id} columns={[
          { key: "t", header: "Post", cell: (r) => r.title },
          { key: "b", header: "Brand", cell: (r) => <BrandDot brand={r.brand} /> },
          { key: "p", header: "Posts to", cell: (r) => <span className="inline-flex gap-2">{r.to.map((p) => <PlatformIcon key={p} platform={p} />)}</span> },
          { key: "s", header: "Status", cell: (r) => <StatusPill status={r.status} /> },
          { key: "a", header: "Action", align: "right", cell: (r) => <Button variant="link">{r.status === "approval" ? "Review" : "Open"}</Button> },
        ]} />
        <div className="grid gap-4 md:grid-cols-2">
          <EmptyState icon="approval" title="Nothing waiting for approval" action={<Button variant="primary" icon="create">New post</Button>}>New posts show up here as soon as they are drafted.</EmptyState>
          <Card className="flex flex-col gap-3 p-5" aria-busy="true" aria-label="Loading example"><Skeleton className="h-5 w-1/3" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-4/5" /><Skeleton className="h-24 w-full" /></Card>
        </div>
      </section>

      <section className="flex flex-col gap-3 pb-10">
        <H>Feedback</H>
        <div className="flex flex-wrap gap-2.5">
          <Button onClick={() => toast("Post approved and scheduled.", { undo: () => toast("Approval undone.") })}>Show toast with Undo</Button>
          <Button onClick={() => toast("Settings saved.")}>Show toast</Button>
          <Button onClick={() => setOpen(true)}>Open dialog</Button>
        </div>
        <Dialog open={open} onClose={() => setOpen(false)} title="Send back to drafts?" footer={<><Button onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" onClick={() => { setOpen(false); toast("Sent back to drafts.", { undo: () => {} }); }}>Send back</Button></>}>
          Dialogs trap focus, close on Esc and return focus to the button that opened them.
        </Dialog>
      </section>
    </div>
  );
}
