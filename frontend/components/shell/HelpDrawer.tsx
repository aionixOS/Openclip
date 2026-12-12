"use client";
import { Icon, type IconName } from "@/components/ds/icons";
import { Drawer } from "@/components/ds/overlay";

const STEPS: { icon: IconName; title: string; body: string }[] = [
  { icon: "create", title: "1 · Create", body: "Start from a template, a carousel style or a research idea. Nightly drafting can do this for you." },
  { icon: "approval", title: "2 · Approve", body: "Every post waits for you. Choose where it goes, then approve. Nothing publishes on its own." },
  { icon: "calendar", title: "3 · Schedule", body: "Approved posts take the next open slot. Upload is private until then." },
  { icon: "analytics", title: "4 · Learn", body: "Analytics and research show what works, so the next batch is better." },
];
const KEYS = [["Search anything", "⌘K"], ["Create a post", "C"], ["This help", "?"], ["Approve / next / previous", "A · J · K"]];

export function HelpDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Drawer open={open} onClose={onClose} title="How it works">
      <ol className="flex list-none flex-col gap-3 p-0">
        {STEPS.map((s) => (
          <li key={s.title} className="flex gap-3 rounded-card border border-line bg-card p-3.5">
            <span className="flex h-9 w-9 flex-none items-center justify-center rounded-btn bg-accent-soft text-accent-text"><Icon name={s.icon} size={18} /></span>
            <div><div className="font-semibold">{s.title}</div><p className="mt-0.5 text-body text-muted">{s.body}</p></div>
          </li>
        ))}
      </ol>
      <div className="flex flex-col gap-2 rounded-card bg-panel2 p-3.5 text-body">
        <div className="font-semibold">Shortcuts</div>
        {KEYS.map(([a, k]) => <div key={a} className="flex justify-between"><span>{a}</span><kbd className="text-muted">{k}</kbd></div>)}
        <p className="text-meta text-muted">Approve, next and previous work on the Approval screen.</p>
      </div>
    </Drawer>
  );
}
