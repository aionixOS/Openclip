"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Icon } from "@/components/ds/icons";
import { Popover } from "@/components/ds/overlay";
import { IconButton, Tooltip, focusRing } from "@/components/ds/primitives";
import { ThemeToggle } from "@/components/ds/theme";
import { cn } from "@/lib/utils";
import { groupPosts, useShellData } from "./data";
import { pageFor } from "./nav";

type Note = { key: string; icon: "approval" | "warning"; text: string; href: string };

function useNotes(): Note[] {
  const { scoped } = useShellData();
  const need = groupPosts(scoped.filter((o) => o.status === "awaiting_approval")).length;
  const failed = scoped.filter((o) => o.status === "failed_retryable" || o.status === "failed_terminal").length;
  return [
    ...(need ? [{ key: "approval", icon: "approval" as const, text: `${need} ${need === 1 ? "post needs" : "posts need"} your approval`, href: "/approval" }] : []),
    ...(failed ? [{ key: "fix", icon: "warning" as const, text: `${failed} ${failed === 1 ? "upload needs" : "uploads need"} a fix`, href: "/content?tab=fix" }] : []),
  ];
}

function Notifications() {
  const notes = useNotes();
  const { originals, error } = useShellData();
  const label = notes.length ? `Notifications, ${notes.length} need attention` : "Notifications";
  const trigger = (
    <button type="button" aria-label={label} className={cn("m-press relative inline-flex h-10 w-10 items-center justify-center rounded-btn border border-line bg-card text-ink hover:bg-panel2", focusRing)}>
      <Icon name="alerts" size={16} />
      {notes.length > 0 && <span aria-hidden className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 text-[10.5px] font-bold text-on-accent">{notes.length}</span>}
    </button>
  );
  return (
    <Popover trigger={trigger} label="Notifications" align="right" className="w-[340px] max-w-[calc(100vw-24px)]">
      {(close) => (
        <div>
          <div className="px-4 pb-2 pt-3.5 font-semibold">Needs your attention</div>
          {error && <p className="px-4 pb-3 text-meta text-muted">Can&rsquo;t reach the server, so this list may be out of date.</p>}
          {notes.map((n) => (
            <Link key={n.key} href={n.href} onClick={close} className={cn("flex items-center gap-3 px-4 py-3 text-body hover:bg-panel2", focusRing)}>
              <Icon name={n.icon} size={16} /><span className="flex-1">{n.text}</span>
            </Link>
          ))}
          {!notes.length && <p className="px-4 pb-4 text-body text-muted">{originals === null && !error ? "Checking…" : "Nothing needs you right now."}</p>}
        </div>
      )}
    </Popover>
  );
}

export function Header({ onSearch, onHelp, onMenu }: { onSearch: () => void; onHelp: () => void; onMenu: () => void }) {
  const page = pageFor(usePathname());
  return (
    <header className="sticky top-0 z-20 flex h-14 flex-none items-center gap-3 border-b border-line bg-panel/80 px-4 backdrop-blur md:px-6">
      <IconButton icon="menu" aria-label="Open menu" onClick={onMenu} className="md:hidden" />
      <span aria-hidden className="hidden text-muted sm:flex"><Icon name={page.icon} size={18} /></span>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[15px] font-semibold leading-tight">{page.title}</div>
        <div className="hidden truncate text-meta text-muted sm:block">{page.desc}</div>
      </div>
      <button type="button" onClick={onSearch} aria-label="Search and commands, shortcut Command K"
        className={cn("m-press hidden h-10 w-64 items-center gap-2 rounded-btn border border-line bg-card px-3 text-body text-muted hover:bg-panel2 lg:flex", focusRing)}>
        <Icon name="search" size={16} /><span className="flex-1 text-left">Search</span><kbd className="rounded-ctl border border-line2 px-1.5 text-[11.5px]">⌘K</kbd>
      </button>
      <Tooltip label="Search (⌘K)"><IconButton icon="search" aria-label="Search" onClick={onSearch} className="lg:hidden" /></Tooltip>
      <Notifications />
      <Tooltip label="How it works (?)"><IconButton icon="help" aria-label="How Content Garden works" onClick={onHelp} /></Tooltip>
      <ThemeToggle />
    </header>
  );
}
