"use client";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Drawer } from "@/components/ds/overlay";
import { ShellDataProvider } from "./data";
import { CreateDialog } from "./CreateDialog";
import { Header } from "./Header";
import { HelpDrawer } from "./HelpDrawer";
import { Palette } from "./Palette";
import { Sidebar, SidebarBody } from "./Sidebar";
import { ShellUi } from "./ui";

const typing = (t: EventTarget | null) => t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [palette, setPalette] = useState(false);
  const [create, setCreate] = useState(false);
  const [help, setHelp] = useState(false);
  const [menu, setMenu] = useState(false);
  const openCreate = useCallback(() => setCreate(true), []);
  const openHelp = useCallback(() => setHelp(true), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((o) => !o); return; }
      if (e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || document.querySelector("dialog[open]")) return;
      if (e.key.toLowerCase() === "c") { e.preventDefault(); setCreate(true); }
      else if (e.key === "?") { e.preventDefault(); setHelp(true); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  if (pathname.startsWith("/design-system")) return <>{children}</>;
  const legacy = pathname.startsWith("/legacy");
  return (
    <ShellDataProvider>
      <ShellUi.Provider value={{ openCreate }}>
      <a href="#main" className="sr-only z-50 rounded-btn bg-accent px-3 py-2 text-on-accent focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Skip to content</a>
      <div className="flex min-h-dvh bg-bg font-ui text-ink">
        <Sidebar onCreate={openCreate} />
        <div className="flex min-w-0 flex-1 flex-col bg-panel">
          <Header onSearch={() => setPalette(true)} onHelp={openHelp} onMenu={() => setMenu(true)} />
          {/* The previous pages are styled for dark only, so they keep a dark scope inside the shell until they are rebuilt. */}
          <main id="main" tabIndex={-1} className="flex-1 outline-none" {...(legacy ? { "data-theme": "dark" } : {})}>
            <div className={legacy ? "min-h-full bg-black text-slate-100" : "mx-auto w-full max-w-[1280px] p-4 md:p-6"}>{children}</div>
          </main>
        </div>
      </div>
      <Drawer open={menu} onClose={() => setMenu(false)} title="Menu" side="left">
        <div className="-mx-5 -mb-5 flex-1"><SidebarBody rail={false} onCreate={() => { setMenu(false); setCreate(true); }} onNavigate={() => setMenu(false)} /></div>
      </Drawer>
      <Palette open={palette} onClose={() => setPalette(false)} onCreate={openCreate} onHelp={openHelp} />
      <CreateDialog open={create} onClose={() => setCreate(false)} />
      <HelpDrawer open={help} onClose={() => setHelp(false)} />
      </ShellUi.Provider>
    </ShellDataProvider>
  );
}
