import { useSyncExternalStore } from "react";

/** A string setting kept in localStorage, readable with a hook and settable from anywhere (palette, shortcuts). */
export function persisted<T extends string>(key: string, fallback: T, allowed: readonly T[]) {
  const listeners = new Set<() => void>();
  const get = (): T => {
    try { const v = localStorage.getItem(key) as T | null; return v && allowed.includes(v) ? v : fallback; } catch { return fallback; }
  };
  const set = (v: T) => {
    try { localStorage.setItem(key, v); } catch { /* private mode: lasts until reload */ }
    listeners.forEach((f) => f());
  };
  const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
  const use = () => useSyncExternalStore(subscribe, get, () => fallback);
  return { use, set, get };
}

export const sidebar = persisted<"open" | "rail">("cg-sidebar", "open", ["open", "rail"]);
export const brandScope = persisted<string>("cg-brand", "all", ["all", "gg", "ok", "ta", "cc"]);
