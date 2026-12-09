"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, useEffect, useRef } from "react";
import { Menu, Search, Settings, X } from "lucide-react";

const LINKS = [["/", "Dashboard"], ["/library", "Garden"], ["/originals", "Flowers"], ["/channels", "Channels"], ["/research", "Research"], ["/style-library", "Library"], ["/production", "Production"], ["/projects", "Projects"]] as const;

export function Navbar() {
    const pathname = usePathname();
    const router = useRouter();
    const searchParams = useSearchParams();
    const [searchValue, setSearchValue] = useState(searchParams.get("q") || "");
    const [menuOpen, setMenuOpen] = useState(false);
    const input = useRef<HTMLInputElement>(null);
    const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
    const active = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

    // Follow the URL (back button, a link), but never overwrite what is being typed.
    useEffect(() => {
        if (document.activeElement !== input.current) setSearchValue(searchParams.get("q") || "");
    }, [searchParams]);
    useEffect(() => {
        if (!menuOpen) return;
        const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [menuOpen]);

    // On the Garden the list filters as you type (300 ms after the last key) and keeps its other filters;
    // anywhere else Enter takes you there, so typing never yanks you off the page you're on.
    const search = (val: string, now = false) => {
        clearTimeout(timer.current);
        if (!now && pathname !== "/library") return;
        timer.current = setTimeout(() => {
            const q = new URLSearchParams(pathname === "/library" ? searchParams.toString() : "");
            if (val.trim()) q.set("q", val.trim());
            else q.delete("q");
            const url = q.size ? `/library?${q}` : "/library";
            if (pathname === "/library") router.replace(url, { scroll: false });
            else router.push(url);
        }, now ? 0 : 300);
    };

    const links = (cls: (on: boolean) => string) =>
        LINKS.map(([href, label]) => (
            <Link key={href} href={href} onClick={() => setMenuOpen(false)} aria-current={active(href) ? "page" : undefined} className={cls(active(href))}>
                {label}
            </Link>
        ));

    return (
        <header className="sticky top-0 z-50 w-full border-b border-white/[0.08] bg-black/90 backdrop-blur-xl px-4 sm:px-6 lg:px-20 py-4">
            <div className="mx-auto flex max-w-7xl items-center justify-between gap-4">
                <div className="flex items-center gap-8">
                    <Link href="/" className="flex items-center gap-3">
                        <div className="flex h-10 w-10 items-center justify-center rounded-xl overflow-hidden flex-shrink-0">
                            <img src="/logo.svg" alt="" className="h-full w-full object-contain" />
                        </div>
                        <span className="whitespace-nowrap text-xl font-bold tracking-tight text-white">Content Garden</span>
                    </Link>
                    <nav aria-label="Main" className="hidden md:flex items-center gap-1">
                        {links((on) => `rounded-full px-3 py-1.5 text-sm font-medium transition-colors ${on ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 hover:text-white"}`)}
                    </nav>
                </div>

                <div className="flex flex-1 items-center justify-end gap-2">
                    <form role="search" className="relative hidden lg:block w-full max-w-xs" onSubmit={(e) => { e.preventDefault(); search(searchValue, true); }}>
                        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden />
                        <input
                            ref={input}
                            aria-label="Search petals"
                            className="w-full rounded-full bg-white/5 border border-white/10 py-2 pl-10 pr-4 text-sm text-white placeholder-slate-500 focus:border-primary focus:outline-none transition-colors"
                            placeholder="Search petals…"
                            type="search"
                            value={searchValue}
                            onChange={(e) => { setSearchValue(e.target.value); search(e.target.value); }}
                        />
                    </form>
                    <Link href="/settings" aria-label="Settings" aria-current={active("/settings") ? "page" : undefined}
                        className={`flex h-9 w-9 items-center justify-center rounded-full glass glass-hover transition-colors ${active("/settings") ? "text-white" : "text-slate-300"}`}>
                        <Settings className="h-4 w-4" aria-hidden />
                    </Link>
                    <button type="button" className="flex h-9 w-9 items-center justify-center rounded-full glass glass-hover text-slate-300 md:hidden"
                        aria-label={menuOpen ? "Close menu" : "Open menu"} aria-expanded={menuOpen} aria-controls="mobile-nav" onClick={() => setMenuOpen((o) => !o)}>
                        {menuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
                    </button>
                </div>
            </div>
            {/* Drops from the bar that opened it and folds back into it */}
            {menuOpen && (
                <nav id="mobile-nav" aria-label="Main" className="mx-auto mt-3 grid max-w-7xl gap-1 border-t border-white/10 pt-3 md:hidden [animation:riseIn_160ms_ease-out]">
                    {links((on) => `rounded-lg px-3 py-2.5 text-sm font-medium ${on ? "bg-white/10 text-white" : "text-slate-300 hover:bg-white/5"}`)}
                </nav>
            )}
        </header>
    );
}
