"use client";

import { RefObject, useEffect } from "react";

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),video[controls],[tabindex]:not([tabindex="-1"])';

/** Keeps Tab inside a dialog or drawer while it is open, focuses it on open ([data-autofocus] first),
 * and hands focus back to whatever opened it on close. */
export function useFocusTrap(ref: RefObject<HTMLElement | null>) {
    useEffect(() => {
        const el = ref.current;
        if (!el) return;
        const back = document.activeElement as HTMLElement | null;
        (el.querySelector<HTMLElement>("[data-autofocus]") ?? el.querySelector<HTMLElement>(FOCUSABLE))?.focus();
        // Tab cycles through the dialog and the toasts ([data-trap-allow]), so an Undo stays reachable by keyboard.
        const onKey = (e: KeyboardEvent) => {
            if (e.key !== "Tab") return;
            const extra = [...document.querySelectorAll<HTMLElement>("[data-trap-allow]")].flatMap((r) => [...r.querySelectorAll<HTMLElement>(FOCUSABLE)]);
            const f = [...el.querySelectorAll<HTMLElement>(FOCUSABLE), ...extra];
            if (!f.length) return;
            e.preventDefault();
            const i = f.indexOf(document.activeElement as HTMLElement);
            f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
        };
        el.addEventListener("keydown", onKey);
        return () => { el.removeEventListener("keydown", onKey); back?.focus?.(); };
    }, [ref]);
}
