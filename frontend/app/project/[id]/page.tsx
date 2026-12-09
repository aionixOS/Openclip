"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, Download, ExternalLink, FileQuestion, Play, Scissors, TriangleAlert, Zap } from "lucide-react";
import { getProject, getApiBaseUrl, createProject } from "@/lib/api";
import { useProjectProgress } from "@/lib/websocket";
import { Project, Clip } from "@/lib/types";
import { Badge, EmptyState, Skeleton, ErrorBanner, btnPrimary, btnGhost, card } from "@/components/library/ui";

function formatDuration(s: number) {
    const m = Math.floor(s / 60);
    const sec = Math.round(s % 60);
    return `${m}:${sec.toString().padStart(2, "0")}`;
}

function getYouTubeId(url: string) {
    const m = url.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/)([^&?/]+)/);
    return m ? m[1] : null;
}

const STAGE_LABEL: Record<string, string> = {
    downloading: "Downloading the source video…",
    transcribing: "Extracting captions…",
    analyzing: "Finding the best moments…",
    processing: "Cutting petals…",
    done: "Complete",
    error: "Failed",
};

export default function ProjectPage() {
    const id = useParams().id as string;
    const router = useRouter();
    const [project, setProject] = useState<(Project & { clips: Clip[] }) | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const [retrying, setRetrying] = useState(false);

    const load = useCallback(() => getProject(id).then((data) => { setProject(data); setError(null); }, (err) => setError(err instanceof Error ? err.message : "Not found")), [id]);
    useEffect(() => { load(); }, [load]);

    const isProcessing = !!project && !["done", "error"].includes(project.status);
    const progress = useProjectProgress(isProcessing ? id : null);
    // When the pipeline finishes, fetch the result in place (no page reload, the scroll position stays).
    useEffect(() => { if (progress.stage === "done" || progress.stage === "error") load(); }, [progress.stage, load]);

    const tryAgain = async () => {
        if (!project) return;
        setRetrying(true);
        try { const { project_id } = await createProject(project.youtube_url); router.push(`/project/${project_id}`); }
        catch (e) { setError(`Couldn't start again: ${(e as Error).message}`); setRetrying(false); }
    };

    if (!project) {
        return (
            <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
                {error ? (
                    <EmptyState icon={FileQuestion} title="Project not found" action={<Link href="/projects" className={btnGhost}><ArrowLeft className="h-4 w-4" /> All projects</Link>}>{error}</EmptyState>
                ) : (
                    <div role="status" aria-label="Loading project" className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
                        <Skeleton className="aspect-video rounded-3xl" />
                        <Skeleton className="h-96" />
                    </div>
                )}
            </div>
        );
    }

    const ytId = getYouTubeId(project.youtube_url);
    const clips = project.clips ?? [];
    const selectedClip = clips.find((c) => c.id === selectedId) ?? clips[0] ?? null;
    const pct = Math.min(100, Math.max(0, progress.percent));
    const stageLabel = STAGE_LABEL[progress.stage] ?? STAGE_LABEL[project.status] ?? "Processing…";

    return (
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
            <Link href="/projects" className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-400 hover:text-white"><ArrowLeft className="h-4 w-4" /> Projects</Link>
            <div className="mb-6 flex flex-wrap items-center gap-3">
                <h1 className="min-w-0 text-2xl font-bold text-white">{project.title || "Untitled project"}</h1>
                <Badge tone={project.status === "done" ? "success" : project.status === "error" ? "danger" : "info"} className="capitalize">{project.status === "error" ? "Failed" : project.status}</Badge>
            </div>
            {error && <ErrorBanner message={error} />}

            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
                <section className="flex min-w-0 flex-col gap-6">
                    <div className="relative aspect-video overflow-hidden rounded-3xl bg-black ring-1 ring-inset ring-white/[0.08]">
                        {selectedClip ? (
                            <video src={`${getApiBaseUrl()}${selectedClip.file_path}`} controls className="h-full w-full object-contain" key={selectedClip.id} />
                        ) : ytId ? (
                            <iframe src={`https://www.youtube.com/embed/${ytId}`} title="Source video" className="h-full w-full"
                                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowFullScreen />
                        ) : (
                            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-slate-600">
                                <Play className="h-12 w-12" />
                                <p className="text-sm">No video available</p>
                            </div>
                        )}
                    </div>

                    {isProcessing && (
                        <div className={`${card} space-y-4 p-6`}>
                            <div className="flex items-center justify-between">
                                <p className="text-sm font-semibold text-slate-100">{stageLabel}</p>
                                <p className="font-bold tabular-nums text-violet-300">{Math.round(pct)}%</p>
                            </div>
                            <div className="h-2 w-full overflow-hidden rounded-full bg-white/5" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label={stageLabel}>
                                <div className="h-full rounded-full bg-gradient-to-r from-primary to-violet-500 transition-[width] duration-500" style={{ width: `${pct}%` }} />
                            </div>
                            <div className="custom-scrollbar max-h-32 space-y-1 overflow-y-auto rounded-xl bg-black/40 p-4 font-mono text-xs ring-1 ring-inset ring-white/5" aria-live="polite">
                                {progress.logs.length === 0
                                    ? <span className="italic text-slate-600">{progress.connected ? "Waiting for the first update…" : "Connecting…"}</span>
                                    : progress.logs.map((log, i) => <p key={i} className="text-slate-400">{log}</p>)}
                            </div>
                        </div>
                    )}

                    <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                        {[
                            { label: "Status", val: project.status === "error" ? "Failed" : project.status.charAt(0).toUpperCase() + project.status.slice(1) },
                            { label: "Petals", val: `${clips.length} cut` },
                            { label: "Source video", val: ytId ? `YouTube: ${ytId}` : "Unknown" },
                            { label: "Created", val: new Date(project.created_at).toLocaleDateString() },
                        ].map(({ label, val }) => (
                            <div key={label} className={`${card} p-4`}>
                                <p className="mb-1 text-xs text-slate-500">{label}</p>
                                <p className="truncate text-sm font-bold text-white">{val}</p>
                            </div>
                        ))}
                    </div>

                    <a href={project.youtube_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-sm text-violet-300 hover:text-white">
                        <ExternalLink className="h-4 w-4" /> Open the source video on YouTube
                    </a>
                </section>

                <aside className={`${card} flex flex-col lg:sticky lg:top-24 lg:max-h-[calc(100vh-8rem)]`} aria-label="Petals">
                    <div className="flex items-center justify-between border-b border-white/[0.06] p-5">
                        <h2 className="flex items-center gap-2 font-bold text-white"><Scissors className="h-4 w-4 text-violet-300" /> Petals</h2>
                        {clips.length > 0 && <Badge tone="accent">{clips.length}</Badge>}
                    </div>

                    <div className="custom-scrollbar flex-1 space-y-3 overflow-y-auto p-4">
                        {clips.length === 0 && project.status === "error" ? (
                            <EmptyState icon={TriangleAlert} tone="danger" title="Cutting failed"
                                action={<button onClick={tryAgain} disabled={retrying} className={btnPrimary}>{retrying ? "Starting…" : "Try again"}</button>}>
                                No petals were cut from this video. Trying again starts a new project from the same link.
                            </EmptyState>
                        ) : clips.length === 0 && project.status === "done" ? (
                            <EmptyState icon={Scissors} title="No petals cut">No moment in this video made the cut.</EmptyState>
                        ) : clips.length === 0 ? (
                            <div role="status" className="space-y-3"><Skeleton className="h-24" /><Skeleton className="h-24" /><p className="text-center text-xs text-slate-500">{stageLabel}</p></div>
                        ) : (
                            clips.map((clip, i) => {
                                const isSelected = selectedClip?.id === clip.id;
                                return (
                                    <div key={clip.id} className={`flex gap-3 rounded-2xl p-3 ring-1 ring-inset transition-colors ${isSelected ? "bg-primary/10 ring-primary/50" : "bg-white/[0.02] ring-white/[0.06] hover:ring-white/20"}`}>
                                        <button onClick={() => setSelectedId(clip.id)} aria-pressed={isSelected} className="flex min-w-0 flex-1 gap-3 text-left">
                                            <span className="relative flex aspect-[9/16] w-14 flex-shrink-0 items-center justify-center rounded-lg bg-slate-900">
                                                <Play className={`h-5 w-5 ${isSelected ? "text-violet-300" : "text-white/60"}`} />
                                                <span className="absolute left-1 top-1 rounded bg-primary px-1 text-[9px] font-bold text-white">{formatDuration(clip.duration)}</span>
                                            </span>
                                            <span className="min-w-0">
                                                <span className="line-clamp-2 text-xs font-bold leading-snug text-white">{clip.title || `Petal ${i + 1}`}</span>
                                                {clip.viral_score !== undefined && (
                                                    <span className="mt-2 flex items-center gap-1.5 text-[10px] text-slate-400">
                                                        Score <span className="h-1 w-12 rounded-full bg-white/10"><span className="block h-full rounded-full bg-violet-400" style={{ width: `${clip.viral_score * 10}%` }} /></span>
                                                        <span className="font-bold text-violet-300">{clip.viral_score}/10</span>
                                                    </span>
                                                )}
                                            </span>
                                        </button>
                                        <a href={`${getApiBaseUrl()}${clip.file_path}`} download aria-label={`Download ${clip.title || `petal ${i + 1}`}`}
                                            className="self-start rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-white"><Download className="h-4 w-4" /></a>
                                    </div>
                                );
                            })
                        )}
                    </div>

                    {project.status === "done" && (
                        <div className="border-t border-white/[0.06] p-4">
                            <Link href="/create" className={`${btnPrimary} w-full`}><Zap className="h-4 w-4" /> Cut more petals</Link>
                        </div>
                    )}
                </aside>
            </div>
        </div>
    );
}
