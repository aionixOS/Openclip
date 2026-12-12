"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { listOriginals, type OriginalPublication } from "@/lib/originals";
import { inScope, type BrandScope } from "@/lib/brands";
import { brandScope } from "./store";

type Shell = { originals: OriginalPublication[] | null; error: string | null; reload: () => Promise<void>; scope: BrandScope; scoped: OriginalPublication[] };
const Ctx = createContext<Shell>({ originals: null, error: null, reload: async () => {}, scope: "all", scoped: [] });
export const useShellData = () => useContext(Ctx);

/** Read-only: one GET of the originals queue, refreshed every 60 s while the tab is visible. Feeds the bell, badges and ⌘K posts. */
export function ShellDataProvider({ children }: { children: ReactNode }) {
  const [originals, setOriginals] = useState<OriginalPublication[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const scope = brandScope.use() as BrandScope;
  const reload = useCallback(() => {
    return listOriginals().then((o) => { setOriginals(o); setError(null); }).catch((e: Error) => setError(e.message || "Can't reach the server"));
  }, []);
  useEffect(() => {
    void reload();
    const t = setInterval(() => { if (document.visibilityState === "visible") void reload(); }, 60_000);
    return () => clearInterval(t);
  }, [reload]);
  const scoped = useMemo(() => (originals ?? []).filter((o) => inScope(scope, o.destination_id)), [originals, scope]);
  return <Ctx.Provider value={{ originals, error, reload, scope, scoped }}>{children}</Ctx.Provider>;
}

/** Posts = one per content_id (a delivery fans out to one row per account). */
export function groupPosts(rows: OriginalPublication[]) {
  const by = new Map<string, OriginalPublication[]>();
  for (const r of rows) by.set(r.content_id, [...(by.get(r.content_id) ?? []), r]);
  return [...by.values()];
}
