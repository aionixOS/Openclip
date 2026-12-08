/** A placeholder block while data loads (pulses; reduced motion stills it via globals.css). Size it with className. */
export function Skeleton({ className = "" }: { className?: string }) {
    return <div aria-hidden className={`animate-pulse rounded-xl bg-white/[0.05] ${className}`} />;
}

/** `n` skeleton blocks inside a region screen readers announce as loading. */
export function Loading({ n = 3, className = "h-20", label = "Loading" }: { n?: number; className?: string; label?: string }) {
    return (
        <div role="status" aria-busy="true" aria-label={label} className="space-y-3">
            {Array.from({ length: n }, (_, i) => <Skeleton key={i} className={className} />)}
        </div>
    );
}
