"use client";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { BRANDS, Icon, type IconName } from "@/components/ds/icons";
import { setTheme } from "@/components/ds/theme";
import { cn } from "@/lib/utils";
import { groupPosts, useShellData } from "./data";
import { ALL_PAGES } from "./nav";
import { brandScope } from "./store";

type Item = { id: string; group: "Go to" | "Actions" | "Posts"; label: string; hint?: string; icon: IconName; run: () => void };

/** ⌘K: navigate, run actions, find posts, switch brand or theme. A native <dialog> gives the focus trap and Esc. */
export function Palette({ open, onClose, onCreate, onHelp }: { open: boolean; onClose: () => void; onCreate: () => void; onHelp: () => void }) {
  const router = useRouter();
  const ref = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const uid = useId();
  const { scoped } = useShellData();

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) { d.showModal(); input.current?.focus(); }
    if (!open && d.open) d.close();
  }, [open]);

  const items = useMemo<Item[]>(() => {
    const go = (href: string) => () => router.push(href);
    const posts = groupPosts(scoped).slice(0, 200).map((g): Item => ({ id: "p" + g.at(0)!.content_id, group: "Posts", label: g[0].title || "Untitled", hint: g.map((r) => r.destination_name).filter(Boolean).join(" · "), icon: "content", run: go(`/content?post=${g[0].content_id}`) }));
    return [
      ...ALL_PAGES.map((p): Item => ({ id: "g" + p.href, group: "Go to", label: p.label, icon: p.icon, run: go(p.href) })),
      { id: "a-create", group: "Actions", label: "Create a post", hint: "C", icon: "create", run: onCreate },
      { id: "a-help", group: "Actions", label: "How it works", hint: "?", icon: "help", run: onHelp },
      ...(["dark", "light", "auto"] as const).map((t): Item => ({ id: "t" + t, group: "Actions", label: `Theme: ${t}`, icon: t === "dark" ? "moon" : t === "light" ? "sun" : "monitor", run: () => setTheme(t) })),
      ...[{ id: "all", name: "All brands" }, ...BRANDS].map((b): Item => ({ id: "b" + b.id, group: "Actions", label: `Show ${b.name}`, icon: "channels", run: () => brandScope.set(b.id) })),
      ...posts,
    ];
  }, [scoped, router, onCreate, onHelp]);

  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (t ? items.filter((i) => (i.label + " " + (i.hint ?? "")).toLowerCase().includes(t)) : items.filter((i) => i.group !== "Posts")).slice(0, 40);
  }, [items, q]);
  const cur = Math.min(at, Math.max(shown.length - 1, 0));

  const pick = (i?: Item) => { if (!i) return; onClose(); i.run(); };
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setAt((cur + 1) % shown.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAt((cur - 1 + shown.length) % shown.length); }
    else if (e.key === "Enter") { e.preventDefault(); pick(shown[cur]); }
  };
  useEffect(() => { document.getElementById(`${uid}-${cur}`)?.scrollIntoView({ block: "nearest" }); }, [cur, uid]);

  return (
    <dialog ref={ref} aria-label="Search and commands" onClose={() => { setQ(""); setAt(0); onClose(); }} onClick={(e) => { if (e.target === ref.current) onClose(); }}
      className="ds-dialog m-pop mt-24 w-[min(560px,calc(100vw-32px))] rounded-dlg border border-line bg-card p-0 text-ink shadow-ds">
      <div className="flex items-center gap-2.5 border-b border-line px-4">
        <Icon name="search" size={16} />
        <input ref={input} value={q} onChange={(e) => { setQ(e.target.value); setAt(0); }} onKeyDown={key} role="combobox" aria-expanded aria-controls={`${uid}-list`} aria-activedescendant={shown.length ? `${uid}-${cur}` : undefined} aria-autocomplete="list"
          placeholder="Search pages, actions and posts" aria-label="Search pages, actions and posts" className="h-12 flex-1 bg-transparent text-body outline-none placeholder:text-muted" />
      </div>
      <ul id={`${uid}-list`} role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto p-1.5">
        {shown.map((it, n) => (
          <li key={it.id} id={`${uid}-${n}`} role="option" aria-selected={n === cur} onMouseMove={() => setAt(n)} onClick={() => pick(it)}
            className={cn("flex cursor-pointer items-center gap-3 rounded-ctl px-3 py-2.5 text-body", n === cur && "bg-accent-soft text-accent-text")}>
            <Icon name={it.icon} size={16} /><span className="flex-1 truncate">{it.label}</span>
            {it.hint && <span className="truncate text-meta text-muted">{it.hint}</span>}
            <span className="w-14 text-right text-[11.5px] text-muted">{it.group}</span>
          </li>
        ))}
        {!shown.length && <li className="px-3 py-6 text-center text-body text-muted">Nothing matches &ldquo;{q}&rdquo;.</li>}
      </ul>
    </dialog>
  );
}
