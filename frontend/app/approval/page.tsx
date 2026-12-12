"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { BrandDot, Icon, PlatformIcon } from "@/components/ds/icons";
import { EmptyState, Skeleton } from "@/components/ds/feedback";
import { Button, Card, focusRing } from "@/components/ds/primitives";
import { PostThumbs } from "@/components/posts/queue";
import { approvable, fmtSlot, usePostActions } from "@/components/posts/parts";
import { useShellData } from "@/components/shell/data";
import { nextSlot, originalThumbUrl, originalVideoUrl, type OriginalPublication as Row } from "@/lib/originals";
import { accountOf, platformOf, toPosts } from "@/lib/posts";
import { cn } from "@/lib/utils";

const typing = (t: EventTarget | null) => t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));

function Chip({ row, slot, busy, onToggle }: { row: Row; slot?: string; busy: boolean; onToggle: () => void }) {
  const on = row.status === "awaiting_approval";
  const toggleable = on || row.status === "set_aside";
  const label = `${accountOf(row)} on ${platformOf(row)}`;
  const body = (
    <>
      <PlatformIcon platform={platformOf(row)} size={16} />
      <span className="flex flex-col items-start text-left leading-tight">
        <span className="font-medium">{accountOf(row)}</span>
        <span className="text-meta text-muted">{!toggleable ? row.status.replace("_", " ") : !on ? "Skipped" : row.problems.length ? "Needs a fix" : slot ? fmtSlot(slot) : "Next open slot"}</span>
      </span>
      {toggleable && <Icon name={on ? "check" : "close"} size={14} />}
    </>
  );
  const cls = cn("m-press flex min-h-12 items-center gap-2.5 rounded-btn border px-3 py-1.5 text-body", on ? "border-accent bg-accent-soft text-accent-text" : "border-line2 bg-card text-muted", focusRing);
  return toggleable
    ? <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={busy} onClick={onToggle} className={cn(cls, "disabled:opacity-60")}>{body}</button>
    : <span className={cls}>{body}</span>;
}

export default function ApprovalPage() {
  const { originals, error, reload, scoped } = useShellData();
  const router = useRouter();
  const params = useSearchParams();
  const actions = usePostActions();
  const queue = useMemo(() => toPosts(scoped).filter((p) => p.stage === "approval").reverse(), [scoped]);
  const wanted = params.get("post");
  const at = queue.findIndex((p) => p.id === wanted);
  const idx = queue.length ? Math.max(at, 0) : -1;
  const post = idx >= 0 ? queue[idx] : null;

  const go = (i: number) => { if (queue.length) router.replace(`/approval?post=${queue[(i + queue.length) % queue.length].id}`, { scroll: false }); };
  const [slots, setSlots] = useState<Record<string, string>>({});
  const destKey = post?.rows.filter((r) => r.status === "awaiting_approval").map((r) => r.destination_id).join(",") ?? "";
  useEffect(() => {
    let live = true;
    for (const d of new Set(destKey ? destKey.split(",") : [])) nextSlot(d).then((s) => live && setSlots((m) => ({ ...m, [d]: s.publish_at }))).catch(() => {});
    return () => { live = false; };
  }, [destKey, originals]);

  const ready = post ? approvable(post) : [];
  const skipped = post?.rows.filter((r) => r.status === "set_aside") ?? [];
  // once a post leaves the queue, land on the one that followed it
  const afterwards = queue.length > 1 ? queue[(idx + 1) % queue.length].id : null;
  const moveOn = () => { if (afterwards) router.replace(`/approval?post=${afterwards}`, { scroll: false }); };
  const approve = async () => { if (post && ready.length && !actions.busy) { if (await actions.approve(ready)) moveOn(); } };
  const sendBack = async () => { if (post && !actions.busy) { if (await actions.setAside(post.rows.filter((r) => r.status === "awaiting_approval"), "Sent back to drafts")) moveOn(); } };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || document.querySelector("dialog[open]")) return;
      const k = e.key.toLowerCase();
      if (k === "a") { e.preventDefault(); approve(); } else if (k === "j") go(idx + 1); else if (k === "k") go(idx - 1);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  if (originals === null && !error) return <div className="grid gap-6 lg:grid-cols-[320px_1fr]"><Skeleton className="aspect-[9/16] w-full" /><Skeleton className="h-80 w-full" /></div>;
  if (originals === null) return <EmptyState icon="warning" title="Can't load posts" action={<Button onClick={() => void reload()}>Try again</Button>}>{error}</EmptyState>;
  if (!post) return (
    <EmptyState icon="approval" title="Nothing waiting for approval" action={<Link href="/content" className={cn("m-press inline-flex min-h-10 items-center rounded-btn border border-line2 bg-card px-4 text-body font-medium hover:bg-panel2", focusRing)}>See all content</Link>}>
      New posts show up here as soon as Creative Studio delivers them.
    </EmptyState>
  );

  const hero = post.rows[0];
  const privacies = [...new Set(ready.map((r) => r.privacy))];
  const media = hero.format === "carousel" || hero.pieces[0] === "jpg" || hero.pieces[0] === "png";
  return (
    <div className="flex flex-col gap-6">
      {error && <p role="alert" className="rounded-btn border border-line2 bg-card p-3 text-body text-muted">Can&rsquo;t reach the server, so this queue may be out of date.</p>}
      <div className="m-page grid gap-6 lg:grid-cols-[minmax(240px,320px)_1fr]">
        <Card className="mx-auto w-full max-w-[320px] overflow-hidden p-0">
          <div className="aspect-[9/16] bg-thumb">
            {media
              // eslint-disable-next-line @next/next/no-img-element
              ? <img src={originalVideoUrl(hero.id)} alt={`Preview of ${post.title}`} className="h-full w-full object-contain" />
              : <video key={hero.id} controls preload="metadata" playsInline aria-label={`Preview of ${post.title}`} poster={hero.has_thumbnail ? originalThumbUrl(hero.id) : undefined} src={originalVideoUrl(hero.id)} className="h-full w-full object-contain" />}
          </div>
        </Card>

        <div className="flex min-w-0 flex-col gap-5">
          <div className="flex items-center gap-2 text-meta text-muted">
            {post.brand && <BrandDot brand={post.brand} />}
            <span className="flex-1" aria-live="polite">{idx + 1} of {queue.length} waiting</span>
            <Button onClick={() => go(idx - 1)} disabled={queue.length < 2} aria-keyshortcuts="K">Previous<kbd className="text-muted">K</kbd></Button>
            <Button onClick={() => go(idx + 1)} disabled={queue.length < 2} aria-keyshortcuts="J">Next<kbd className="text-muted">J</kbd></Button>
          </div>
          <div>
            <h2 className="text-page leading-tight">{post.title}</h2>
            {post.hook && <p className="mt-1.5 text-body text-muted">Hook: {post.hook}</p>}
          </div>

          <section aria-labelledby="where" className="flex flex-col gap-2.5">
            <h3 id="where" className="text-cardt">Where it posts</h3>
            <div className="flex flex-wrap gap-2">
              {[...post.rows].sort((a, b) => a.platform.localeCompare(b.platform)).map((r) => (
                <Chip key={r.id} row={r} slot={slots[r.destination_id]} busy={actions.busy}
                  onToggle={() => (r.status === "awaiting_approval" ? actions.setAside([r], `Skipped ${accountOf(r)}`) : actions.restore([r]))} />
              ))}
            </div>
            <p className="text-meta text-muted">
              {privacies.length === 1 ? `Posts ${privacies[0]}.` : privacies.length > 1 ? "Privacy differs by account." : ""} Approving takes each account&rsquo;s next open slot. {skipped.length > 0 && `${skipped.length} skipped, tap to bring back.`}
            </p>
            {post.rows.filter((r) => r.status === "awaiting_approval" && r.problems.length > 0).map((r) => (
              <p key={r.id} role="alert" className="flex gap-2 rounded-btn border border-line2 bg-card p-3 text-body"><Icon name="warning" size={16} className="mt-0.5 flex-none text-warn" /><span><strong>{accountOf(r)} can&rsquo;t be approved yet:</strong> {r.problems.join("; ")}</span></p>
            ))}
          </section>

          {actions.error && <p role="alert" className="flex items-start gap-2 rounded-btn border border-crit bg-card p-3 text-body"><Icon name="warning" size={16} className="mt-0.5 flex-none text-crit" /><span className="flex-1">{actions.error}</span><button type="button" onClick={actions.clearError} className={cn("text-accent-text underline", focusRing)}>Dismiss</button></p>}

          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" icon="check" onClick={approve} disabled={!ready.length || actions.busy} aria-keyshortcuts="A">
              Approve &amp; schedule · {ready.length} {ready.length === 1 ? "account" : "accounts"}<kbd className="rounded-ctl bg-on-accent/15 px-1.5 text-[11.5px]">A</kbd>
            </Button>
            <Button onClick={sendBack} disabled={actions.busy}>Send back to drafts</Button>
            <Link href="/legacy/originals" className={cn("text-body text-accent-text underline-offset-[3px] hover:underline", focusRing)}>Edit copy or thumbnail</Link>
          </div>
        </div>
      </div>

      <section aria-label="Approval queue" className="flex flex-col gap-2">
        <h3 className="text-cardt">Queue</h3>
        <PostThumbs posts={queue} current={post.id} onPick={(p) => router.replace(`/approval?post=${p.id}`, { scroll: false })} />
      </section>
    </div>
  );
}
