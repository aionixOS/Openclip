"use client";

/** A switch. `label` is its accessible name; pass `id` and a <label htmlFor> when the caption is visible.
 * Callers flip their own state at once (optimistic) and roll back on error; `pending` dims it while the save runs. */
export function Toggle({ checked, onChange, label, id, pending = false, disabled = false }: {
    checked: boolean; onChange: (v: boolean) => void; label: string; id?: string; pending?: boolean; disabled?: boolean;
}) {
    return (
        <button
            id={id}
            type="button"
            role="switch"
            aria-checked={checked}
            aria-label={label}
            aria-busy={pending || undefined}
            disabled={disabled}
            onClick={() => onChange(!checked)}
            className={`relative h-6 w-11 flex-none rounded-full transition-colors active:scale-[0.96] disabled:opacity-40 ${checked ? "bg-primary" : "bg-white/15"} ${pending ? "opacity-70" : ""}`}
        >
            <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-[left] duration-200 ${checked ? "left-[22px]" : "left-0.5"}`} />
        </button>
    );
}
