"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";

/** A value kept in the URL (?key=), so a tab or filter survives reload, back and a shared link.
 * Anything not in `allowed` reads as `fallback`; the fallback itself is left out of the URL. */
export function useUrlState<T extends string>(key: string, fallback: T, allowed: readonly T[]): [T, (v: T) => void] {
    const params = useSearchParams();
    const router = useRouter();
    const path = usePathname();
    const raw = params.get(key) as T | null;
    const value = raw && allowed.includes(raw) ? raw : fallback;
    const set = (v: T) => {
        const q = new URLSearchParams(params.toString());
        if (v === fallback) q.delete(key);
        else q.set(key, v);
        router.replace(q.size ? `${path}?${q}` : path, { scroll: false });
    };
    return [value, set];
}
