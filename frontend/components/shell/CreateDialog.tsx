"use client";
import Link from "next/link";
import { Icon, type IconName } from "@/components/ds/icons";
import { Dialog } from "@/components/ds/feedback";
import { Button, focusRing } from "@/components/ds/primitives";
import { cn } from "@/lib/utils";

// D5: nothing in this repo can start a draft, so Create sends you to where a draft starts.
const WAYS: { icon: IconName; title: string; body: string; href: string }[] = [
  { icon: "reel", title: "Template reel", body: "Pick a Creative Studio template.", href: "/library?tab=templates" },
  { icon: "carousel", title: "Carousel post", body: "Pick a post style.", href: "/library?tab=styles" },
  { icon: "research", title: "From a research idea", body: "Start from what is trending for a brand.", href: "/library?tab=research" },
];

export function CreateDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Create a post" footer={<Button onClick={onClose}>Cancel</Button>}>
      <ul className="flex list-none flex-col gap-2 p-0">
        {WAYS.map((w) => (
          <li key={w.title}>
            <Link href={w.href} onClick={onClose} className={cn("m-press flex items-center gap-3 rounded-card border border-line bg-panel p-3 hover:bg-panel2", focusRing)}>
              <span className="flex h-10 w-10 flex-none items-center justify-center rounded-btn bg-accent-soft text-accent-text"><Icon name={w.icon} size={18} /></span>
              <span className="flex-1"><span className="block font-semibold text-ink">{w.title}</span><span className="block text-meta">{w.body}</span></span>
              
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-meta">Drafts are made by Creative Studio and your nightly tasks, then land in Content for approval.</p>
    </Dialog>
  );
}
