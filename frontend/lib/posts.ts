import type { BrandId } from "@/components/ds/icons";
import type { StatusKey } from "@/components/ds/primitives";
import { BRAND_DESTINATIONS } from "./brands";
import type { OriginalPublication as Row } from "./originals";

/** One post = every delivery of the same content (one row per account). The unit people approve and read. */
export type Post = {
  id: string; // content_id
  title: string;
  hook: string | null;
  format: Row["format"];
  rows: Row[];
  brand: BrandId | null;
  stage: StatusKey | "pruned";
  createdAt: string;
};

const ACTIVE: Row["status"][] = ["awaiting_approval", "approved", "uploading", "published", "failed_retryable", "failed_terminal"];
export const isActive = (r: Row) => ACTIVE.includes(r.status);

/** What a post is, from its rows. Most pressing first: a waiting row decides it, then a failure, then what is queued or live.
 *  All rows set aside = draft (sent back); all rejected = pruned (not listed). */
export function stageOf(rows: Row[]): Post["stage"] {
  const has = (...s: Row["status"][]) => rows.some((r) => s.includes(r.status));
  if (has("awaiting_approval")) return "approval";
  if (has("failed_retryable", "failed_terminal")) return "fix";
  if (has("approved", "uploading")) return "scheduled";
  if (has("published")) return rows.some((r) => r.status === "published" && r.privacy !== "private") ? "published" : "uploaded";
  if (has("set_aside")) return "draft";
  return "pruned";
}

export const brandOf = (destinationId: string): BrandId | null =>
  (Object.keys(BRAND_DESTINATIONS) as BrandId[]).find((b) => BRAND_DESTINATIONS[b].includes(destinationId)) ?? null;

export function toPosts(rows: Row[]): Post[] {
  const by = new Map<string, Row[]>();
  for (const r of rows) by.set(r.content_id, [...(by.get(r.content_id) ?? []), r]);
  return [...by.values()].map((rs) => ({
    id: rs[0].content_id, title: rs[0].title, hook: rs[0].hook, format: rs[0].format, rows: rs,
    brand: brandOf(rs[0].destination_id), stage: stageOf(rs), createdAt: rs.map((r) => r.created_at).sort()[0],
  })).sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1));
}

export const platformOf = (r: Row) => (r.platform === "instagram" || r.platform === "threads" ? r.platform : "youtube") as "youtube" | "instagram" | "threads";
export const accountOf = (r: Row) => r.ig_username ? `@${r.ig_username}` : r.yt_channel_title || r.destination_name || "Account";
