"use client";
import { useSyncExternalStore } from "react";
import { Icon } from "./icons";
import { Tooltip } from "./primitives";

export type Theme = "dark" | "light" | "auto";
const KEY = "cg-theme";
const ORDER: Theme[] = ["dark", "light", "auto"];
const ICON = { dark: "moon", light: "sun", auto: "monitor" } as const;

/** Inline in <head> (before paint) so a saved light theme never flashes dark. */
export const themeInitScript = `try{var t=localStorage.getItem("${KEY}");document.documentElement.dataset.theme=t==="light"||t==="auto"?t:"dark"}catch(e){document.documentElement.dataset.theme="dark"}`;

// The <html data-theme> attribute is the single source of truth; components subscribe to it, so no provider is needed.
const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
const read = (): Theme => { const t = document.documentElement.dataset.theme; return t === "light" || t === "auto" ? t : "dark"; };

export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem(KEY, t); } catch { /* private mode: the theme just won't persist */ }
  listeners.forEach((f) => f());
}

export const useTheme = () => useSyncExternalStore(subscribe, read, () => "dark" as Theme);

export function ThemeToggle() {
  const theme = useTheme();
  const next = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];
  const label = `Theme: ${theme}. Switch to ${next}`;
  return (
    <Tooltip label={label}>
      <button type="button" onClick={() => setTheme(next)} aria-label={label}
        className="m-press inline-flex h-10 w-10 items-center justify-center rounded-btn border border-line bg-card text-ink hover:bg-panel2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
        <Icon name={ICON[theme]} size={16} />
      </button>
    </Tooltip>
  );
}
