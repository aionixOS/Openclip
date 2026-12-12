"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { ArrowRight, Download, Link2, Play, Scissors, TriangleAlert } from "lucide-react";
import { createProject, getProject, getSettings, saveSettings, getApiBaseUrl } from "@/lib/api";
import { Clip, Settings } from "@/lib/types";
import { useProjectProgress } from "@/lib/websocket";
import { PageHeader, Tabs, EmptyState, btnPrimary, btnGhost, fieldCls, inputCls, card } from "@/components/library/ui";

const STAGE_LABELS: Record<string, string> = {
    downloading: "Downloading the source video…",
    transcribing: "Extracting captions…",
    analyzing: "Finding the best moments…",
    processing: "Cutting and reframing petals…",
    done: "All petals ready",
    error: "Cutting failed",
};
const PROVIDERS: { id: Settings["llm_provider"]; label: string }[] = [
    { id: "openai", label: "OpenAI" }, { id: "anthropic", label: "Claude" }, { id: "gemini", label: "Gemini" }, { id: "ollama", label: "Ollama" },
];

function formatDuration(s: number) {
    const m = Math.floor(s / 60);
    const sec = Math.round(s % 60);
    return `${m}:${sec.toString().padStart(2, "0")}`;
}

export default function CreateProjectPage() {
    const [url, setUrl] = useState("");
    const [isProcessing, setIsProcessing] = useState(false);
    const [generatedClips, setGeneratedClips] = useState<Clip[] | null>(null); // null until a run finishes
    const [projectId, setProjectId] = useState<string | null>(null);
    const [apiError, setApiError] = useState<string | null>(null);
    const [hasApiKey, setHasApiKey] = useState<boolean | null>(null);
    const [saved, setSaved] = useState<{ provider: Settings["llm_provider"]; model: string } | null>(null);
    const [provider, setProvider] = useState<Settings["llm_provider"]>("openai");
    const [model, setModel] = useState("gpt-4o");
    const logBox = useRef<HTMLDivElement>(null);

    const { stage, percent, message, logs } = useProjectProgress(projectId);

    useEffect(() => {
        getSettings()
            .then(s => {
                setHasApiKey(s.has_api_key);
                setProvider(s.llm_provider);
                setModel(s.llm_model);
                setSaved({ provider: s.llm_provider, model: s.llm_model });
            })
            .catch(console.error);
    }, []);

    // Follow the log inside its own box; the page itself doesn't jump.
    useEffect(() => { if (logBox.current) logBox.current.scrollTop = logBox.current.scrollHeight; }, [logs]);

    useEffect(() => {
        if (stage === "done" && projectId) {
            getProject(projectId)
                .then(data => { setGeneratedClips(data.clips || []); setIsProcessing(false); })
                .catch((e) => { setApiError(`The petals were cut, but couldn't be loaded: ${(e as Error).message}`); setIsProcessing(false); });
        } else if (stage === "error") {
            setApiError(`Cutting failed${message ? `: ${message}` : "."} Press Cut petals to try again.`);
            setIsProcessing(false);
        }
    }, [stage, projectId, message]);

    const handlePaste = async () => {
        try { setUrl(await navigator.clipboard.readText()); } catch { /* clipboard refused: paste by hand */ }
    };

    // The pipeline reads the provider from Settings, so a change here is saved there; the form says so before you submit.
    const changesDefault = !!saved && (saved.provider !== provider || saved.model !== model);

    const handleGenerate = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!url.trim() || isProcessing) return;
        setIsProcessing(true);
        setGeneratedClips(null);
        setApiError(null);
        setProjectId(null);
        try {
            if (changesDefault) { await saveSettings({ llm_provider: provider, llm_model: model }); setSaved({ provider, model }); }
            const { project_id } = await createProject(url.trim());
            setProjectId(project_id);
        } catch (e) {
            setApiError(`Couldn't start: ${(e as Error).message}`);
            setIsProcessing(false);
        }
    };

    const clampedPercent = Math.min(100, Math.max(0, percent));
    const isLive = isProcessing && projectId;
    const finished = generatedClips !== null && !isProcessing;

    return (
        <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6">
            <PageHeader title="New project" subtitle="Paste a YouTube link. The pipeline downloads, transcribes, finds the best moments and cuts them into petals." />

            {hasApiKey === false && (
                <div className="mb-6 flex items-center justify-between gap-4 rounded-xl bg-amber-500/10 px-4 py-3 ring-1 ring-inset ring-amber-400/20">
                    <p className="flex items-center gap-2 text-sm text-amber-200"><TriangleAlert className="h-4 w-4 flex-shrink-0" /> No AI provider key saved. Finding moments needs one.</p>
                    <Link href="/settings" className={`${btnGhost} !py-1.5 text-xs`}>Open Settings</Link>
                </div>
            )}

            {!isLive && !finished && (
                <form onSubmit={handleGenerate} className={`${card} space-y-6 p-6`}>
                    <div>
                        <label htmlFor="yt-url" className="mb-2 block text-xs font-semibold text-slate-400">YouTube link</label>
                        <div className="flex gap-2">
                            <div className="relative flex-1">
                                <Link2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" aria-hidden />
                                <input id="yt-url" value={url} onChange={e => setUrl(e.target.value)} className={`${inputCls} py-2.5 pl-9`} placeholder="https://youtu.be/…" type="url" required />
                            </div>
                            <button type="button" onClick={handlePaste} className={btnGhost}>Paste</button>
                        </div>
                    </div>

                    <div className="grid gap-4 sm:grid-cols-2">
                        <div>
                            <p id="provider-label" className="mb-2 text-xs font-semibold text-slate-400">AI provider</p>
                            <Tabs pills label="AI provider" value={provider} onChange={setProvider} items={PROVIDERS} />
                        </div>
                        <div>
                            <label htmlFor="model" className="mb-2 block text-xs font-semibold text-slate-400">Model</label>
                            <input id="model" value={model} onChange={e => setModel(e.target.value)} className={`${fieldCls} w-full`} placeholder="gpt-4o" />
                        </div>
                    </div>
                    {changesDefault && <p className="text-xs text-amber-200">Cutting with {PROVIDERS.find((p) => p.id === provider)?.label} · {model} also makes it your default in Settings.</p>}

                    {apiError && (
                        <p role="alert" className="flex items-start gap-2 rounded-xl bg-rose-500/10 px-4 py-3 text-sm text-rose-200 ring-1 ring-inset ring-rose-400/30">
                            <TriangleAlert className="mt-0.5 h-4 w-4 flex-shrink-0" /> <span>{apiError}{projectId && <> <Link href={`/project/${projectId}`} className="underline">Open the project</Link></>}</span>
                        </p>
                    )}

                    <button type="submit" disabled={isProcessing} className={`${btnPrimary} w-full !py-3`}><Scissors className="h-4 w-4" /> {isProcessing ? "Starting…" : "Cut petals"}</button>
                </form>
            )}

            {isLive && (
                <div className="space-y-6">
                    <div className={`${card} space-y-5 p-6`}>
                        <div className="flex items-end justify-between">
                            <div>
                                <p className="text-lg font-semibold text-slate-100">{STAGE_LABELS[stage] || message || "Processing…"}</p>
                                <p className="mt-1 text-sm text-slate-400">{PROVIDERS.find((p) => p.id === provider)?.label} · {model}</p>
                            </div>
                            <p className="text-3xl font-bold tabular-nums text-violet-300">{Math.round(clampedPercent)}%</p>
                        </div>
                        <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/5" role="progressbar" aria-valuenow={Math.round(clampedPercent)} aria-valuemin={0} aria-valuemax={100} aria-label="Progress">
                            <div className="h-full rounded-full bg-gradient-to-r from-primary to-violet-500 transition-[width] duration-500" style={{ width: `${clampedPercent}%` }} />
                        </div>
                    </div>

                    <div className={`${card} p-5`}>
                        <h2 className="mb-3 text-sm font-semibold text-white">Pipeline output</h2>
                        <div ref={logBox} aria-live="polite" className="custom-scrollbar h-48 space-y-1.5 overflow-y-auto rounded-xl bg-black/40 p-4 font-mono text-xs leading-relaxed ring-1 ring-inset ring-white/5">
                            {logs.length === 0 ? (
                                <p className="italic text-slate-500">Connecting to the pipeline…</p>
                            ) : (
                                logs.map((log, i) => {
                                    const isErr = /error/i.test(log);
                                    const isWarn = /warn/i.test(log);
                                    const isOk = /done|complete|success/i.test(log);
                                    // the hook already stamps each line with its time
                                    return <p key={i} className={isErr ? "text-red-400" : isWarn ? "text-amber-400" : isOk ? "text-emerald-400" : "text-slate-300"}>{log}</p>;
                                })
                            )}
                        </div>
                    </div>

                    <div className={`${card} flex items-center justify-between gap-4 p-4`}>
                        <p className="text-sm text-slate-300">You can leave this page: cutting continues in the background.</p>
                        <Link href={`/project/${projectId}`} className="inline-flex flex-shrink-0 items-center gap-1 text-sm font-semibold text-violet-300 hover:text-white">Open project <ArrowRight className="h-4 w-4" /></Link>
                    </div>
                </div>
            )}

            {finished && generatedClips.length === 0 && (
                <EmptyState icon={Scissors} title="No petals cut" action={
                    <div className="flex gap-2">
                        <button onClick={() => setGeneratedClips(null)} className={btnPrimary}>Try another video</button>
                        <Link href={`/project/${projectId}`} className={btnGhost}>Open the project</Link>
                    </div>
                }>No moment in this video made the cut.</EmptyState>
            )}

            {finished && generatedClips.length > 0 && (
                <div className="space-y-6">
                    <h2 className="text-2xl font-bold text-white">{generatedClips.length} petal{generatedClips.length === 1 ? "" : "s"} cut</h2>
                    <div className="grid gap-3">
                        {generatedClips.map(clip => (
                            <div key={clip.id} className={`${card} flex gap-4 p-4`}>
                                <div className="relative flex aspect-[9/16] w-20 flex-shrink-0 items-center justify-center rounded-xl bg-slate-900">
                                    <Play className="h-6 w-6 text-violet-300/70" />
                                    <span className="absolute left-1.5 top-1.5 rounded bg-primary px-1 text-[10px] font-bold text-white">{formatDuration(clip.duration)}</span>
                                </div>
                                <div className="flex min-w-0 flex-1 flex-col justify-between">
                                    <div>
                                        <h3 className="line-clamp-2 text-sm font-bold text-white">{clip.title || `Petal ${formatDuration(clip.start_time)} – ${formatDuration(clip.end_time)}`}</h3>
                                        {clip.viral_score !== undefined && <p className="mt-1 text-xs text-slate-400">Score <span className="font-bold text-violet-300">{clip.viral_score}/10</span></p>}
                                        {clip.reason && <p className="mt-1 line-clamp-2 text-xs text-slate-500">{clip.reason}</p>}
                                    </div>
                                    <div className="mt-3 flex gap-2">
                                        <a href={`${getApiBaseUrl()}${clip.file_path}`} target="_blank" rel="noreferrer" className={`${btnGhost} !py-1.5 text-xs`}><Play className="h-3.5 w-3.5" /> Preview</a>
                                        <a href={`${getApiBaseUrl()}${clip.file_path}`} download className={`${btnGhost} !py-1.5 text-xs`}><Download className="h-3.5 w-3.5" /> Download</a>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                    <div className="flex gap-2">
                        <Link href={`/project/${projectId}`} className={btnPrimary}>Open the project <ArrowRight className="h-4 w-4" /></Link>
                        <button onClick={() => setGeneratedClips(null)} className={btnGhost}>Cut another video</button>
                    </div>
                </div>
            )}
        </div>
    );
}
