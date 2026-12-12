"use client";
import { BrandDot } from "@/components/ds/icons";
import { focusRing } from "@/components/ds/primitives";
import type { Post } from "@/lib/posts";
import { cn } from "@/lib/utils";
import { PlatformIcons, Thumb } from "./parts";

/** A strip of posts to pick from. aria-current marks the one on screen. */
export function PostThumbs({ posts, current, onPick }: { posts: Post[]; current?: string; onPick: (p: Post) => void }) {
  return (
    <ul className="flex list-none gap-2 overflow-x-auto p-1">
      {posts.map((p) => (
        <li key={p.id}>
          <button type="button" aria-current={p.id === current ? "true" : undefined} onClick={() => onPick(p)}
            className={cn("m-press flex w-56 items-center gap-3 rounded-btn border bg-card p-2 text-left hover:bg-panel2", p.id === current ? "border-accent" : "border-line", focusRing)}>
            <Thumb row={p.rows[0]} className="h-14 w-10" />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-body font-medium">{p.title}</span>
              <span className="flex items-center gap-2 text-meta text-muted">{p.brand && <BrandDot brand={p.brand} className="text-meta" />}<PlatformIcons rows={p.rows} /></span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
