import type { IconName } from "@/components/ds/icons";

export type Page = { href: string; label: string; icon: IconName; title: string; desc: string; phase: number };

// One-line descriptions are working copy (the prototype does not define them).
export const HOME: Page = { href: "/", label: "Home", icon: "home", title: "Home", desc: "What needs you today", phase: 3 };
export const CONTENT: Page = { href: "/content", label: "Content", icon: "content", title: "Content", desc: "Every post, across every account", phase: 3 };
export const CALENDAR: Page = { href: "/calendar", label: "Calendar", icon: "calendar", title: "Calendar", desc: "When posts go out, per account", phase: 4 };
export const ANALYTICS: Page = { href: "/analytics", label: "Analytics", icon: "analytics", title: "Analytics", desc: "What is working", phase: 5 };
export const AUTOMATIONS: Page = { href: "/automations", label: "Automations", icon: "automations", title: "Automations", desc: "What runs without you", phase: 4 };
export const LIBRARY: Page = { href: "/library", label: "Library", icon: "library", title: "Library", desc: "Research, styles, templates and music", phase: 5 };
export const CHANNELS: Page = { href: "/channels", label: "Channels", icon: "channels", title: "Channels", desc: "Brands and their connected accounts", phase: 5 };
export const SETTINGS: Page = { href: "/settings", label: "Settings", icon: "settings", title: "Settings", desc: "Preferences for this studio", phase: 5 };
export const APPROVAL: Page = { href: "/approval", label: "Approval", icon: "approval", title: "Approval", desc: "Review each post, then approve", phase: 3 };

export const WORKFLOW = [HOME, CONTENT, CALENDAR, ANALYTICS];
export const SETUP = [AUTOMATIONS, LIBRARY, CHANNELS];
export const ALL_PAGES = [HOME, CONTENT, APPROVAL, CALENDAR, ANALYTICS, AUTOMATIONS, LIBRARY, CHANNELS, SETTINGS];

const LEGACY: Page = { href: "/legacy", label: "Previous design", icon: "warning", title: "Previous design", desc: "Kept until its replacement ships", phase: 6 };

/** Page for the current path (longest match). */
export function pageFor(pathname: string): Page {
  if (pathname.startsWith("/legacy")) return LEGACY;
  return [...ALL_PAGES].sort((a, b) => b.href.length - a.href.length).find((p) => (p.href === "/" ? pathname === "/" : pathname === p.href || pathname.startsWith(p.href + "/"))) ?? HOME;
}

/** Sidebar item that should show aria-current for this path (the Approval focus view lives under Content). */
export const navFor = (pathname: string) => (pathname.startsWith("/approval") ? CONTENT.href : pageFor(pathname).href);
