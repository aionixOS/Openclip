import type { ComponentType, SVGProps } from "react";
import { BarChart3, Flower2, ChevronsUpDown, CircleHelp, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Sun, Table2, Undo2, X } from "lucide-react";
import { cn } from "@/lib/utils";

// One icon set: 24 grid, 1.75 stroke, round caps, one meaning per name. Paths are the design-system board's;
// a few extras (theme, close, table/chart toggle, undo) come from lucide-react with the same stroke.
const PATHS = {
  home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  content: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  approval: "M22 12h-6l-2 3h-4l-2-3H2M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z",
  calendar: "M8 2v4M16 2v4M3 9h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z",
  analytics: "M3 3v18h18M7 16v-4M12 16V8M17 16v-7",
  automations: "M13 2 3 14h9l-1 8 10-12h-9z",
  library: "M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5zM4 19.5V21h16",
  channels: "M4.9 19.1a10 10 0 0 1 0-14.2M19.1 4.9a10 10 0 0 1 0 14.2M7.8 16.2a6 6 0 0 1 0-8.4M16.2 7.8a6 6 0 0 1 0 8.4M12 12h.01",
  settings: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  create: "M12 5v14M5 12h14",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-4.3-4.3",
  alerts: "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0",
  idea: "M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z",
  draft: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
  scheduled: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2",
  uploaded: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12",
  published: "M22 11.1V12a10 10 0 1 1-5.9-9.1M22 4 12 14l-3-3",
  warning: "M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01",
  research: "M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3",
  trending: "M22 7l-8.5 8.5-5-5L2 17M16 7h6v6",
  reel: "M15 10l5-3v10l-5-3zM3 6h12v12H3z",
  carousel: "M3 5h14v14H3zM21 7v12a2 2 0 0 1-2 2H7",
  music: "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  nightly: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
  check: "M20 6 9 17l-5-5",
  // platforms (YouTube and Instagram from the Studio v6 prototype; Threads has no mark in the design, so the generic @ stands in)
  youtube: "M2.5 7.5c.3-1.6 1.6-2.7 3.2-2.8C7.7 4.6 10 4.5 12 4.5s4.3.1 6.3.2c1.6.1 2.9 1.2 3.2 2.8.2 1.4.3 3 .3 4.5s-.1 3.1-.3 4.5c-.3 1.6-1.6 2.7-3.2 2.8-2 .1-4.3.2-6.3.2s-4.3-.1-6.3-.2c-1.6-.1-2.9-1.2-3.2-2.8-.2-1.4-.3-3-.3-4.5s.1-3.1.3-4.5zM10 9l5 3-5 3z",
  instagram: "M7 2h10a5 5 0 0 1 5 5v10a5 5 0 0 1-5 5H7a5 5 0 0 1-5-5V7a5 5 0 0 1 5-5zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM17.5 6.5h.01",
  threads: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8",
} as const;

const EXTRA = { sun: Sun, moon: Moon, monitor: Monitor, table: Table2, chart: BarChart3, undo: Undo2, close: X, chevron: ChevronsUpDown, help: CircleHelp, menu: Menu, collapse: PanelLeftClose, expand: PanelLeftOpen, flower: Flower2 } as const;

export type IconName = keyof typeof PATHS | keyof typeof EXTRA;
export const ICON_NAMES = Object.keys(PATHS) as (keyof typeof PATHS)[];

export function Icon({ name, size = 18, className }: { name: IconName; size?: number; className?: string }) {
  if (name in EXTRA) {
    const Lucide = EXTRA[name as keyof typeof EXTRA] as ComponentType<SVGProps<SVGSVGElement> & { size?: number; strokeWidth?: number }>;
    return <Lucide aria-hidden size={size} strokeWidth={1.75} className={cn("flex-none", className)} />;
  }
  return (
    <svg aria-hidden viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" className={cn("flex-none", className)}>
      <path d={PATHS[name as keyof typeof PATHS]} />
    </svg>
  );
}

export type Platform = "youtube" | "instagram" | "threads";
const PLATFORM_LABEL: Record<Platform, string> = { youtube: "YouTube", instagram: "Instagram", threads: "Threads" };

/** Platform mark. Carries its own accessible name, so it can stand alone in a "Posts to" cell. */
export function PlatformIcon({ platform, size = 16, className }: { platform: Platform; size?: number; className?: string }) {
  return (
    <span role="img" aria-label={PLATFORM_LABEL[platform]} title={PLATFORM_LABEL[platform]} className={cn("inline-flex text-muted", className)}>
      <Icon name={platform} size={size} />
    </span>
  );
}

// Fixed order, fixed colours (--b1..--b4). Identity only: always rendered beside the name.
export const BRANDS = [
  { id: "gg", name: "Golden Geeks", color: "var(--b1)" },
  { id: "ok", name: "Okapi Gamer", color: "var(--b2)" },
  { id: "ta", name: "The Aware One", color: "var(--b3)" },
  { id: "cc", name: "Chilled Clips", color: "var(--b4)" },
] as const;
export type BrandId = (typeof BRANDS)[number]["id"];

export function BrandDot({ brand, className, dotOnly }: { brand: BrandId; className?: string; dotOnly?: boolean }) {
  const b = BRANDS.find((x) => x.id === brand)!;
  return (
    <span className={cn("inline-flex items-center gap-2 text-body", className)}>
      <span aria-hidden className="h-2.5 w-2.5 flex-none rounded-full" style={{ background: b.color }} />
      {!dotOnly && b.name}
    </span>
  );
}
