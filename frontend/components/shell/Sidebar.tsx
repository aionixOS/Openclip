"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { BRANDS, BrandDot, Icon, type BrandId } from "@/components/ds/icons";
import { Popover } from "@/components/ds/overlay";
import { Button, Tooltip, focusRing } from "@/components/ds/primitives";
import { cn } from "@/lib/utils";
import { brandScope, sidebar } from "./store";
import { useShellData } from "./data";
import { groupPosts } from "./data";
import { SETTINGS, SETUP, WORKFLOW, navFor, type Page } from "./nav";

function NavLink({ page, rail, current, badge, onNavigate }: { page: Page; rail: boolean; current: boolean; badge?: number; onNavigate?: () => void }) {
  const link = (
    <Link href={page.href} aria-current={current ? "page" : undefined} onClick={onNavigate}
      className={cn("m-press flex h-10 items-center gap-3 rounded-btn px-3 text-body font-medium", current ? "bg-accent-soft text-accent-text" : "text-ink hover:bg-panel2", rail && "justify-center px-0", focusRing)}>
      <span className="relative flex"><Icon name={page.icon} size={18} />
        {rail && !!badge && <span aria-hidden className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-accent" />}
      </span>
      {rail ? <span className="sr-only">{page.label}{badge ? `, ${badge} need attention` : ""}</span> : <span className="flex-1">{page.label}</span>}
      {!rail && !!badge && <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11.5px] font-semibold text-accent-text">{badge}</span>}
    </Link>
  );
  return rail ? <Tooltip label={page.label} side="right">{link}</Tooltip> : link;
}

function BrandSwitcher({ rail }: { rail: boolean }) {
  const scope = brandScope.use();
  const cur = BRANDS.find((b) => b.id === scope);
  const trigger = (
    <button type="button" aria-label={`Brand: ${cur?.name ?? "All brands"}. Change`}
      className={cn("m-press flex h-11 w-full items-center gap-2.5 rounded-btn border border-line bg-card px-3 text-left text-body font-semibold hover:bg-panel2", rail && "justify-center px-0", focusRing)}>
      {cur ? <BrandDot brand={cur.id as BrandId} dotOnly={rail} className="min-w-0 flex-1 truncate font-semibold" /> : <><Icon name="channels" size={16} />{!rail && <span className="flex-1 truncate">All brands</span>}</>}
      {!rail && <Icon name="chevron" size={14} />}
    </button>
  );
  return (
    <Popover trigger={trigger} label="Choose a brand" className="w-60">
      {(close) => (
        <ul className="p-1.5">
          {[{ id: "all", name: "All brands" }, ...BRANDS].map((b) => (
            <li key={b.id}>
              <button type="button" aria-pressed={scope === b.id} onClick={() => { brandScope.set(b.id); close(); }}
                className={cn("flex h-10 w-full items-center gap-2.5 rounded-ctl px-2.5 text-body hover:bg-panel2", scope === b.id && "bg-accent-soft text-accent-text", focusRing)}>
                {b.id === "all" ? <><Icon name="channels" size={16} /><span className="flex-1 text-left">{b.name}</span></> : <BrandDot brand={b.id as BrandId} className="flex-1" />}
                {scope === b.id && <Icon name="check" size={14} />}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Popover>
  );
}

export function SidebarBody({ rail, onCreate, onNavigate }: { rail: boolean; onCreate: () => void; onNavigate?: () => void }) {
  const pathname = usePathname();
  const active = navFor(pathname);
  const { scoped } = useShellData();
  const approvals = groupPosts(scoped.filter((o) => o.status === "awaiting_approval")).length;
  const badge = (p: Page) => (p.href === "/content" ? approvals : 0);
  const group = (label: string, pages: Page[]) => (
    <div className="flex flex-col gap-0.5">
      {!rail && <div className="px-3 pb-1 pt-3 text-[11.5px] font-semibold uppercase tracking-wide text-muted">{label}</div>}
      {rail && <div className="my-2 h-px bg-line" />}
      {pages.map((p) => <NavLink key={p.href} page={p} rail={rail} current={active === p.href} badge={badge(p)} onNavigate={onNavigate} />)}
    </div>
  );
  return (
    <nav aria-label="Main" className="flex h-full flex-col gap-3 p-3">
      <BrandSwitcher rail={rail} />
      {rail ? (
        <Tooltip label="Create (C)" side="right"><Button variant="primary" icon="create" aria-label="Create" onClick={onCreate} className="h-10 w-full px-0" /></Tooltip>
      ) : (
        <Button variant="primary" icon="create" onClick={onCreate} className="w-full justify-start">Create<span className="ml-auto rounded-ctl bg-on-accent/15 px-1.5 text-[11.5px] font-semibold">C</span></Button>
      )}
      <div className="flex flex-1 flex-col overflow-y-auto">
        {group("Workflow", WORKFLOW)}
        {group("Setup", SETUP)}
      </div>
      <NavLink page={SETTINGS} rail={rail} current={active === SETTINGS.href} onNavigate={onNavigate} />
    </nav>
  );
}

export function Sidebar({ onCreate }: { onCreate: () => void }) {
  const rail = sidebar.use() === "rail";
  return (
    <aside className={cn("m-side sticky top-0 hidden h-dvh flex-none flex-col border-r border-line bg-side md:flex", rail ? "w-[72px]" : "w-[248px]")}>
      <div className={cn("flex h-14 flex-none items-center gap-2 border-b border-line px-4", rail && "justify-center px-0")}>
        <span aria-hidden className="flex h-7 w-7 flex-none items-center justify-center rounded-btn bg-accent text-on-accent"><Icon name="flower" size={16} /></span>
        {!rail && <span className="flex-1 truncate text-[15px] font-semibold">Content Garden</span>}
        {!rail && <Tooltip label="Collapse sidebar"><button type="button" aria-label="Collapse sidebar" onClick={() => sidebar.set("rail")} className={cn("m-press flex h-8 w-8 items-center justify-center rounded-ctl text-muted hover:bg-panel2", focusRing)}><Icon name="collapse" size={16} /></button></Tooltip>}
      </div>
      {rail && <div className="flex justify-center pt-2"><Tooltip label="Expand sidebar" side="right"><button type="button" aria-label="Expand sidebar" onClick={() => sidebar.set("open")} className={cn("m-press flex h-9 w-9 items-center justify-center rounded-ctl text-muted hover:bg-panel2", focusRing)}><Icon name="expand" size={16} /></button></Tooltip></div>}
      <div className="min-h-0 flex-1"><SidebarBody rail={rail} onCreate={onCreate} /></div>
    </aside>
  );
}
