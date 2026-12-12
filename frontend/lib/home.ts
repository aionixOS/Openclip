import { BRANDS } from "@/components/ds/icons";
import type { Destination, PublisherStatus } from "./library";
import type { OriginalPublication as Row } from "./originals";
import { toPosts, type Post } from "./posts";

const APPROVED: Row["status"][] = ["approved", "uploading", "published", "failed_retryable", "failed_terminal"];

/** Approved ÷ (approved + pruned), all time, originals only. Null until there is a decision to measure. */
export function approvalRate(rows: Row[]) {
  const approved = rows.filter((r) => APPROVED.includes(r.status)).length, pruned = rows.filter((r) => r.status === "rejected").length;
  return { approved, pruned, rate: approved + pruned ? approved / (approved + pruned) : null };
}

/** Slots from now to the end of Sunday on accounts that take originals, and how many hold an approved post.
 *  ponytail: slot times are read in the browser's time zone; right while every account shares it, wrong for a destination elsewhere. */
export function weekSlots(rows: Row[], dests: Destination[], now = new Date()) {
  const end = new Date(now); end.setDate(end.getDate() + ((7 - end.getDay()) % 7)); end.setHours(23, 59, 59, 999);
  const open = (d: Destination) => {
    let n = 0;
    for (const day = new Date(now); day <= end; day.setDate(day.getDate() + 1))
      for (const t of d.slots.split(",")) { const [h, m] = t.trim().split(":").map(Number); const at = new Date(day); at.setHours(h, m, 0, 0); if (at > now && at <= end) n++; }
    return n;
  };
  const capacity = dests.filter((d) => d.allow_original).reduce((s, d) => s + open(d), 0);
  const filled = rows.filter((r) => (r.status === "approved" || r.status === "uploading") && r.publish_at && new Date(r.publish_at) > now && new Date(r.publish_at) <= end).length;
  return { capacity, filled };
}

export type Health = { ready: number; fix: number; unknown: number; fixNames: string[] };
/** YouTube is ready when the channel is connected. A Meta account with a username is "unknown": its token can't be checked from here. */
export function accountHealth(dests: Destination[], pub: PublisherStatus | null): Health {
  const h: Health = { ready: 0, fix: 0, unknown: 0, fixNames: [] };
  for (const d of dests) {
    const meta = d.platform !== "youtube";
    const ok = meta ? (d.ig_username ? "unknown" : "fix") : pub?.destinations.find((x) => x.id === d.id)?.connected ? "ready" : pub ? "fix" : "unknown";
    h[ok]++;
    if (ok === "fix") h.fixNames.push(d.name);
  }
  return h;
}

export const STAGES = ["draft", "approval", "scheduled", "uploaded", "published"] as const;
export const countByStage = (posts: Post[]) => Object.fromEntries(STAGES.map((s) => [s, posts.filter((p) => p.stage === s).length])) as Record<(typeof STAGES)[number], number>;

export function publishedByBrand(posts: Post[]) {
  const done = posts.filter((p) => p.stage === "published" || p.stage === "uploaded");
  return {
    total: done.length,
    segments: [...BRANDS.map((b) => ({ label: b.name, value: done.filter((p) => p.brand === b.id).length, color: b.color })),
      { label: "Other", value: done.filter((p) => !p.brand).length, color: "var(--bar)" }].filter((s) => s.value > 0),
  };
}
export { toPosts };
