"use client";

import { Suspense, useCallback, useEffect, useState, useRef } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Clapperboard, Link2, Loader2, Play, Plus, Search, Trash2 } from "lucide-react";
import { getProjects, deleteProject, createProject } from "@/lib/api";
import { Project } from "@/lib/types";
import { PageHeader, ErrorBanner, Tabs, Badge, EmptyState, Skeleton, btnPrimary, btnGhost, fieldCls, useToast, useConfirm } from "@/components/library/ui";
import type { Tone } from "@/components/library/ui";

function getYouTubeId(url: string): string | null {
    const match = url.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/)([^&?/]+)/);
    return match ? match[1] : null;
}

function formatTimeAgo(dateStr: string): string {
    const diff = Date.now() - new Date(dateStr).getTime();
    const hours = Math.floor(diff / 3600000);
    if (hours < 1) return "just now";
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    return `${days}d ago`;
}

const STATUS: Record<Project["status"], { label: string; tone: Tone }> = {
    done: { label: "Done", tone: "success" },
    error: { label: "Failed", tone: "danger" },
    pending: { label: "Pending", tone: "neutral" },
    queued: { label: "Queued", tone: "neutral" },
    downloading: { label: "Downloading", tone: "info" },
    transcribing: { label: "Transcribing", tone: "info" },
    analyzing: { label: "Analyzing", tone: "accent" },
    processing: { label: "Rendering", tone: "warning" },
};
const inProgress = (p: Project) => !["done", "error"].includes(p.status);

type Filter = "all" | "processing" | "done" | "error";
const FILTERS: [Filter, string, (p: Project) => boolean][] = [
    ["all", "All", () => true],
    ["processing", "In progress", inProgress],
    ["done", "Done", (p) => p.status === "done"],
    ["error", "Failed", (p) => p.status === "error"],
];
type Sort = "recent" | "oldest" | "petals";

function sortProjects(list: Project[], sort: Sort): Project[] {
    // TODO(human): return the projects ordered for the chosen sort ("recent", "oldest", "petals").
    return list;
}

function Projects() {
    const router = useRouter();
    const searchQuery = useSearchParams().get("q") || "";
    const toast = useToast();
    const confirm = useConfirm();
    const [projects, setProjects] = useState<Project[] | null>(null);
    const [error, setError] = useState("");
    const [filter, setFilter] = useState<Filter>("all");
    const [sort, setSort] = useState<Sort>("recent");
    const [urlInput, setUrlInput] = useState("");
    const [submitting, setSubmitting] = useState(false);
    const [createErr, setCreateErr] = useState("");
    const urlRef = useRef<HTMLInputElement>(null);

    const load = useCallback(() => getProjects().then(
        (p) => { setProjects(p); setError(""); },
        (e) => setError(`Couldn't load projects: ${(e as Error).message}`),
    ), []);
    useEffect(() => { load(); }, [load]);
    // While anything is being cut, keep its status fresh (only in a visible tab).
    const busy = !!projects?.some(inProgress);
    useEffect(() => {
        if (!busy) return;
        const t = setInterval(() => document.visibilityState === "visible" && load(), 10000);
        return () => clearInterval(t);
    }, [busy, load]);

    // Deleting a project deletes its petals: it can't be undone, so it asks first and only disappears once the server agrees.
    const handleDelete = async (p: Project) => {
        const name = p.title || "this project";
        if (!await confirm({ title: `Delete ${name}?`, body: "Its petals and files are deleted too. This can't be undone.", confirmLabel: "Delete", destructive: true })) return;
        try {
            await deleteProject(p.id);
            setProjects((prev) => prev?.filter((x) => x.id !== p.id) ?? prev);
            toast({ message: `Deleted ${name}.` });
        } catch (e) { toast({ tone: "error", message: `Couldn't delete ${name}: ${(e as Error).message}` }); }
    };

    const handleQuickCreate = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!urlInput.trim() || submitting) return;
        setSubmitting(true);
        setCreateErr("");
        try {
            const { project_id } = await createProject(urlInput.trim());
            router.push(`/project/${project_id}`);
        } catch (e) {
            setCreateErr(`Couldn't start the project: ${(e as Error).message}`);
            setSubmitting(false);
        }
    };

    const handlePaste = async () => {
        try {
            setUrlInput(await navigator.clipboard.readText());
            urlRef.current?.focus();
        } catch { urlRef.current?.focus(); } // clipboard refused: the field is focused for a manual paste
    };

    const q = searchQuery.toLowerCase();
    const searched = (projects ?? []).filter((p) => !q || (p.title || "").toLowerCase().includes(q) || (p.youtube_url || "").toLowerCase().includes(q));
    const test = FILTERS.find(([f]) => f === filter)![2];
    const shown = sortProjects(searched.filter(test), sort);

    return (
        <div className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <PageHeader
                title="Projects"
                subtitle="Cut petals from any YouTube video, one project per video."
                actions={<Link href="/create" className={btnGhost}><Plus className="h-4 w-4" /> New project with options</Link>}
            />

            <form onSubmit={handleQuickCreate} className="mb-8">
                <div className="flex flex-col gap-2 sm:flex-row">
                    <label className="relative flex-1">
                        <span className="sr-only">YouTube link</span>
                        <Link2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
                        <input ref={urlRef} value={urlInput} onChange={(e) => setUrlInput(e.target.value)} type="url" required
                            placeholder="Paste a YouTube link…" className={`${fieldCls} w-full py-2.5 pl-9`} />
                    </label>
                    <button type="button" onClick={handlePaste} className={btnGhost}>Paste</button>
                    <button type="submit" disabled={submitting || !urlInput.trim()} className={btnPrimary}>
                        {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Clapperboard className="h-4 w-4" />} {submitting ? "Starting…" : "Cut petals"}
                    </button>
                </div>
                {createErr && <p role="alert" className="mt-2 text-sm text-rose-300">{createErr}</p>}
            </form>

            {error && <ErrorBanner message={error} onRetry={load} />}

            <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
                <Tabs label="Filter projects" value={filter} onChange={setFilter}
                    items={FILTERS.map(([id, label, t]) => ({ id, label, count: projects ? searched.filter(t).length : undefined }))} />
                <label className="flex items-center gap-2 text-sm text-slate-400">
                    Sort by
                    <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className={fieldCls}>
                        <option value="recent" className="bg-slate-900">Newest first</option>
                        <option value="oldest" className="bg-slate-900">Oldest first</option>
                        <option value="petals" className="bg-slate-900">Most petals</option>
                    </select>
                </label>
            </div>

            {projects === null && !error ? (
                <div role="status" aria-label="Loading projects" className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                    {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="aspect-video rounded-2xl" />)}
                </div>
            ) : projects?.length === 0 ? (
                <EmptyState icon={Clapperboard} title="No projects yet">Paste a YouTube link above to cut petals from it.</EmptyState>
            ) : projects && shown.length === 0 ? (
                <EmptyState icon={Search} title={q ? `No projects match “${searchQuery}”` : `No ${FILTERS.find(([f]) => f === filter)![1].toLowerCase()} projects`}
                    action={<button onClick={() => setFilter("all")} className={btnGhost}>Show all projects</button>} />
            ) : (
                <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                    {shown.map((project) => {
                        const ytId = getYouTubeId(project.youtube_url);
                        const s = STATUS[project.status] ?? STATUS.pending;
                        const name = project.title || (ytId ? `YouTube: ${ytId}` : "Untitled");
                        return (
                            <div key={project.id} className="group relative flex flex-col gap-3">
                                <Link href={`/project/${project.id}`} className="relative block aspect-video overflow-hidden rounded-2xl bg-white/[0.03] ring-1 ring-inset ring-white/[0.08]">
                                    {ytId ? (
                                        // eslint-disable-next-line @next/next/no-img-element
                                        <img src={`https://img.youtube.com/vi/${ytId}/hqdefault.jpg`} alt="" className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-105" />
                                    ) : (
                                        <div className="flex h-full w-full items-center justify-center text-slate-600"><Play className="h-10 w-10" /></div>
                                    )}
                                    <span className="absolute right-3 top-3">
                                        <Badge tone={s.tone} className="bg-black/60 backdrop-blur" icon={inProgress(project) ? <Loader2 className="h-3 w-3 animate-spin" /> : undefined}>{s.label}</Badge>
                                    </span>
                                    <span className="sr-only">Open {name}</span>
                                </Link>
                                <div className="flex items-start justify-between gap-2 px-1">
                                    <div className="min-w-0 flex-1">
                                        <Link href={`/project/${project.id}`} className="block truncate text-sm font-bold text-white hover:text-violet-300">{name}</Link>
                                        <p className="mt-0.5 text-xs text-slate-500">
                                            {formatTimeAgo(project.created_at)}
                                            {project.clip_count ? ` · ${project.clip_count} petals` : ""}
                                        </p>
                                    </div>
                                    <button onClick={() => handleDelete(project)} aria-label={`Delete ${name}`}
                                        className="flex-shrink-0 rounded-lg p-1.5 text-slate-500 opacity-0 transition-opacity hover:bg-white/5 hover:text-red-300 focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
                                        <Trash2 className="h-4 w-4" />
                                    </button>
                                </div>
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
}

// useSearchParams needs a Suspense boundary for the production build
export default function ProjectsPage() {
    return (
        <Suspense fallback={null}>
            <Projects />
        </Suspense>
    );
}
