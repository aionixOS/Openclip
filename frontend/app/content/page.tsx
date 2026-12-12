"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { BrandDot } from "@/components/ds/icons";
import { Button, StatusPill, focusRing, type StatusKey } from "@/components/ds/primitives";
import { TabPanel, Tabs } from "@/components/ds/controls";
import { DataTable, type Column } from "@/components/ds/data";
import { EmptyState, Skeleton } from "@/components/ds/feedback";
import { PlatformIcons, Thumb, fmtSlot, usePostActions } from "@/components/posts/parts";
import { useShellData } from "@/components/shell/data";
import { useShellUi } from "@/components/shell/ui";
import { toPosts, type Post } from "@/lib/posts";
import { cn } from "@/lib/utils";

const TABS = ["all", "approval", "drafts", "scheduled", "published", "fix"] as const;
type Tab = (typeof TABS)[number];
const LABEL: Record<Tab, string> = { all: "All", approval: "Needs approval", drafts: "Ideas & drafts", scheduled: "Scheduled", published: "Published", fix: "Needs a fix" };
const IN: Record<Tab, (p: Post) => boolean> = {
  all: () => true, approval: (p) => p.stage === "approval", drafts: (p) => p.stage === "draft", scheduled: (p) => p.stage === "scheduled",
  published: (p) => p.stage === "published" || p.stage === "uploaded", fix: (p) => p.stage === "fix",
};
const EMPTY: Record<Tab, [string, string]> = {
  all: ["No posts yet", "Posts show up here as soon as Creative Studio delivers one."],
  approval: ["Nothing waiting for approval", "New posts land here for your yes or no."],
  drafts: ["No drafts", "Posts you send back from Approval wait here, and can be restored. Ideas aren't tracked yet."],
  scheduled: ["Nothing scheduled", "Approve a post and it takes the next open slot."],
  published: ["Nothing published yet", "Posts appear here once they are uploaded."],
  fix: ["Nothing needs a fix", "An upload that fails shows up here."],
};
const link = cn("text-body font-medium text-accent-text underline-offset-[3px] hover:underline", focusRing);

export default function ContentPage() {
  const { originals, error, reload, scoped } = useShellData();
  const router = useRouter();
  const params = useSearchParams();
  const { openCreate } = useShellUi();
  const actions = usePostActions();
  const [q, setQ] = useState("");
  const posts = useMemo(() => toPosts(scoped).filter((p) => p.stage !== "pruned"), [scoped]);
  const one = params.get("post");
  const raw = params.get("tab") as Tab | null;
  const tab: Tab = raw && TABS.includes(raw) ? raw : "all";
  const shown = (t: Tab) => posts.filter((p) => IN[t](p) && (!one || p.id === one));
  const count = (t: Tab) => shown(t).length;
  const tabs = TABS.filter((t) => t !== "fix" || count("fix") > 0 || tab === "fix").map((t) => ({ id: t, label: LABEL[t], count: count(t) }));
  const needle = q.trim().toLowerCase();
  const rows = shown(tab).filter((p) => !needle || p.title.toLowerCase().includes(needle));
  const setTab = (t: Tab) => { const n = new URLSearchParams(params); if (t === "all") n.delete("tab"); else n.set("tab", t); router.replace(`/content${n.size ? `?${n}` : ""}`, { scroll: false }); };

  const cols: Column<Post>[] = [
    { key: "post", header: "Post", cell: (p) => (
      <span className="flex items-center gap-3"><Thumb row={p.rows[0]} className="h-12 w-9" /><span className="min-w-0"><span className="block max-w-[28ch] truncate">{p.title}</span><span className="text-meta font-normal capitalize text-muted">{p.format}</span></span></span>) },
    { key: "brand", header: "Brand", cell: (p) => (p.brand ? <BrandDot brand={p.brand} /> : <span className="text-muted">Other</span>) },
    { key: "to", header: "Posts to", cell: (p) => <PlatformIcons rows={p.rows} /> },
    { key: "status", header: "Status", cell: (p) => <StatusPill status={p.stage as StatusKey} /> },
    { key: "action", header: "Action", align: "right", cell: (p) => {
      const at = p.rows.map((r) => r.publish_at).filter(Boolean).sort()[0];
      if (p.stage === "approval") return <Link href={`/approval?post=${p.id}`} className={link}>Review</Link>;
      if (p.stage === "draft") return <Button variant="link" disabled={actions.busy} onClick={() => actions.restore(p.rows.filter((r) => r.status === "set_aside"))}>Restore</Button>;
      if (p.stage === "scheduled") return <Link href="/calendar" className={link}>{at ? `See slot · ${fmtSlot(at)}` : "Uploading soon"}</Link>;
      if (p.stage === "fix") return <Link href="/legacy/originals" className={link}>Fix</Link>;
      const url = p.rows.find((r) => r.url)?.url;
      return url ? <a href={url} target="_blank" rel="noreferrer" className={link}>Open<span className="sr-only"> (new tab)</span></a> : <span className="text-muted">No link</span>;
    } },
  ];

  if (originals === null && !error) return <div className="flex flex-col gap-3"><Skeleton className="h-10 w-full" />{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16 w-full" />)}</div>;
  if (originals === null) return <EmptyState icon="warning" title="Can't load posts" action={<Button onClick={() => void reload()}>Try again</Button>}>{error}</EmptyState>;
  return (
    <div className="m-page flex flex-col gap-4">
      {error && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted">Can&rsquo;t reach the server, so this list may be out of date.</p>}
      <Tabs tabs={tabs} value={tab} onChange={setTab} label="Content status" idBase="content" />
      <div className="flex items-center gap-3">
        <label className="sr-only" htmlFor="content-filter">Filter posts by title</label>
        <input id="content-filter" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by title" className={cn("h-10 w-full max-w-xs rounded-btn border border-line bg-card px-3 text-body placeholder:text-muted", focusRing)} />
        <span className="flex-1" />
        <Button variant="primary" icon="create" onClick={openCreate}>New post</Button>
      </div>
      {one && <p className="text-body text-muted">Showing one post. <Link href="/content" className={link}>Show all</Link></p>}
      {actions.error && <p role="alert" className="rounded-btn border border-crit bg-card p-3 text-body">{actions.error} <button type="button" onClick={actions.clearError} className={cn("text-accent-text underline", focusRing)}>Dismiss</button></p>}
      {TABS.filter((t) => t === tab).map((t) => (
        <TabPanel key={t} idBase="content" id={t} active>
          <DataTable columns={cols} rows={rows} rowKey={(p) => p.id} caption={`${LABEL[t]} posts`}
            empty={<EmptyState icon="content" title={needle ? "No posts match that filter" : EMPTY[t][0]}>{needle ? "Try a different title." : EMPTY[t][1]}</EmptyState>} />
        </TabPanel>
      ))}
      <p className="text-meta text-muted">Older clips (petals) are still in <Link href="/legacy/petals" className={link}>the Garden</Link> until the last one publishes.</p>
    </div>
  );
}
