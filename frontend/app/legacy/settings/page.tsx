"use client";

import { useState, useEffect, useCallback } from "react";
import { Check } from "lucide-react";
import { getSettings, saveSettings, getCaptionStyles } from "@/lib/api";
import { Settings, CaptionStyle } from "@/lib/types";
import { PageHeader, ErrorBanner, Tabs, Skeleton, btnPrimary, inputCls, card, useToast } from "@/components/library/ui";

const WHISPER_OPTIONS = [
    { value: "base", label: "Base (Fast)", desc: "Lowest latency" },
    { value: "small", label: "Small (Balanced)", desc: "Optimal performance" },
    { value: "medium", label: "Medium (Accurate)", desc: "Highest precision" },
] as const;
const PROVIDERS: { id: Settings["llm_provider"]; label: string }[] = [
    { id: "openai", label: "OpenAI" }, { id: "anthropic", label: "Anthropic" }, { id: "gemini", label: "Gemini" }, { id: "ollama", label: "Ollama" },
];
const FALLBACK_STYLES = [{ key: "none", label: "No Captions" }, { key: "dynamic", label: "Dynamic" }, { key: "outline", label: "Outline" }, { key: "classic", label: "Classic" }];
const picked = (on: boolean) => on ? "ring-2 ring-violet-400 bg-violet-500/10" : "ring-1 ring-white/10 bg-white/[0.03] hover:ring-white/20";

export default function SettingsPage() {
    const [loaded, setLoaded] = useState(false);
    const [loadError, setLoadError] = useState("");
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const toast = useToast();

    const [provider, setProvider] = useState<Settings["llm_provider"]>("openai");
    const [model, setModel] = useState("gpt-4o");
    const [whisperModel, setWhisperModel] = useState<Settings["whisper_model"]>("base");
    const [captionStyle, setCaptionStyle] = useState("none");
    const [captionStylesList, setCaptionStylesList] = useState<CaptionStyle[]>([]);
    const [apiKey, setApiKey] = useState("");
    const [hasApiKey, setHasApiKey] = useState(false);
    const [editingKey, setEditingKey] = useState(false);

    // If the settings can't be read the form stays hidden: saving it would overwrite the real settings with these defaults.
    const load = useCallback(() => {
        setLoadError("");
        Promise.all([getSettings(), getCaptionStyles()])
            .then(([data, styles]) => {
                setProvider(data.llm_provider ?? "openai");
                setModel(data.llm_model ?? "");
                setWhisperModel(data.whisper_model ?? "base");
                setCaptionStyle(data.caption_style || "none");
                setHasApiKey(Boolean(data.has_api_key));
                setCaptionStylesList(styles);
                setLoaded(true);
            })
            .catch((e) => setLoadError(`Couldn't load settings: ${(e as Error).message}`));
    }, []);
    useEffect(() => { load(); }, [load]);

    const handleProviderChange = (p: Settings["llm_provider"]) => {
        setProvider(p);
        if (p === "openai") setModel("gpt-4o");
        if (p === "anthropic") setModel("claude-sonnet-5-5");
        if (p === "gemini") setModel("gemini-3.5-flash");
        if (p === "ollama") setModel("llama3");
    };

    const handleSave = async (e: React.FormEvent) => {
        e.preventDefault();
        setSaving(true);
        setError(null);
        try {
            const payload: Partial<Settings> & { llm_api_key?: string } = {
                llm_provider: provider,
                llm_model: model,
                whisper_model: whisperModel,
                caption_style: captionStyle,
            };
            const key = apiKey.trim();
            if (key) payload.llm_api_key = key; // an empty field never clears a saved key
            await saveSettings(payload);
            if (key) setHasApiKey(true);
            setEditingKey(false);
            setApiKey("");
            toast({ message: key ? "Settings and API key saved." : "Settings saved." });
        } catch (e) {
            setError(`Couldn't save settings: ${(e as Error).message}`);
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="mx-auto w-full max-w-3xl px-4 py-8 sm:px-6">
            <PageHeader title="Settings" subtitle="Defaults for new projects: the AI that finds moments, transcription, and captions." />
            {loadError && <ErrorBanner message={loadError} onRetry={load} />}

            {!loaded ? (
                !loadError && <div role="status" aria-label="Loading settings" className="space-y-4"><Skeleton className="h-40" /><Skeleton className="h-28" /><Skeleton className="h-32" /></div>
            ) : (
                <form onSubmit={handleSave} className="space-y-6">
                    <section className={`${card} space-y-5 p-6`}>
                        <h2 className="text-lg font-semibold text-white">AI provider</h2>
                        <Tabs label="AI provider" value={provider} onChange={handleProviderChange} items={PROVIDERS} />
                        {provider !== "ollama" && (
                            <div>
                                <label htmlFor="api-key" className="mb-2 block text-xs font-semibold text-slate-400">API key</label>
                                {hasApiKey && !editingKey ? (
                                    <div className="flex items-center justify-between rounded-xl bg-emerald-500/10 p-3 text-sm text-emerald-300 ring-1 ring-inset ring-emerald-400/20">
                                        <span className="flex items-center gap-2"><Check className="h-4 w-4" /> API key saved</span>
                                        <button type="button" onClick={() => setEditingKey(true)} className="rounded-md px-2 py-1 text-xs font-semibold hover:bg-white/5">Change</button>
                                    </div>
                                ) : (
                                    <div className="space-y-2">
                                        <input id="api-key" type="password" autoComplete="off" value={apiKey} onChange={e => setApiKey(e.target.value)}
                                            placeholder={provider === "openai" ? "sk-••••••••••••••••" : provider === "anthropic" ? "sk-ant-••••••••" : "AIza••••••••"} className={inputCls} />
                                        <div className="flex items-center justify-between">
                                            <a href={provider === "openai" ? "https://platform.openai.com" : provider === "anthropic" ? "https://console.anthropic.com" : "https://aistudio.google.com"} target="_blank" rel="noreferrer" className="text-xs font-semibold text-violet-300 hover:underline">
                                                Get an API key →
                                            </a>
                                            {editingKey && <button type="button" onClick={() => { setEditingKey(false); setApiKey(""); }} className="text-xs text-slate-400 hover:text-white">Keep the saved key</button>}
                                        </div>
                                    </div>
                                )}
                            </div>
                        )}
                        <div>
                            <label htmlFor="model-name" className="mb-2 block text-xs font-semibold text-slate-400">Model</label>
                            <input id="model-name" value={model} onChange={e => setModel(e.target.value)} className={inputCls} placeholder="gpt-4o-mini" />
                            {provider === "ollama" && <p className="mt-2 text-xs text-sky-300">Make sure Ollama is running on localhost:11434.</p>}
                        </div>
                    </section>

                    <section className={`${card} space-y-4 p-6`}>
                        <h2 className="text-lg font-semibold text-white">Transcription (Whisper)</h2>
                        <div className="grid gap-3 sm:grid-cols-3">
                            {WHISPER_OPTIONS.map(opt => (
                                <button key={opt.value} type="button" aria-pressed={whisperModel === opt.value} onClick={() => setWhisperModel(opt.value)}
                                    className={`rounded-xl p-4 text-left transition ${picked(whisperModel === opt.value)}`}>
                                    <p className="text-sm font-semibold text-white">{opt.label}</p>
                                    <p className="mt-1 text-xs text-slate-400">{opt.desc}</p>
                                </button>
                            ))}
                        </div>
                    </section>

                    <section className={`${card} space-y-4 p-6`}>
                        <h2 className="text-lg font-semibold text-white">Caption style</h2>
                        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                            {captionStylesList.length > 0 ? captionStylesList.map(style => (
                                <button key={style.key} type="button" aria-pressed={captionStyle === style.key} onClick={() => setCaptionStyle(style.key)} className="space-y-2 text-left">
                                    <div className={`flex aspect-video items-center justify-center rounded-xl transition ${picked(captionStyle === style.key)}`}
                                        style={{ backgroundColor: style.preview_colors.background || undefined }}>
                                        {style.key === "none" ? (
                                            <span className="text-sm font-bold text-slate-600 line-through">THE QUICK</span>
                                        ) : style.animation === "one_word" ? (
                                            <span className="font-black uppercase" style={{ color: style.preview_colors.text || "#fff" }}>QUICK</span>
                                        ) : style.animation === "highlight" ? (
                                            <span className="text-sm font-bold uppercase" style={{ color: style.preview_colors.highlight || "#fff" }}>THE QUICK</span>
                                        ) : (
                                            <span className="text-sm font-bold uppercase" style={{ color: style.preview_colors.text || "#fff" }}>THE QUICK</span>
                                        )}
                                    </div>
                                    <p className={`text-center text-xs font-semibold ${captionStyle === style.key ? "text-violet-300" : "text-slate-400"}`}>{style.name}</p>
                                </button>
                            )) : FALLBACK_STYLES.map(s => (
                                <button key={s.key} type="button" aria-pressed={captionStyle === s.key} onClick={() => setCaptionStyle(s.key)} className="space-y-2">
                                    <div className={`flex aspect-video items-center justify-center rounded-xl ${picked(captionStyle === s.key)}`}>
                                        <span className={`text-sm font-bold ${captionStyle === s.key ? "text-violet-300" : "text-slate-600"}`}>THE QUICK</span>
                                    </div>
                                    <p className={`text-center text-xs font-semibold ${captionStyle === s.key ? "text-violet-300" : "text-slate-400"}`}>{s.label}</p>
                                </button>
                            ))}
                        </div>
                    </section>

                    {error && <p role="alert" className="rounded-xl bg-rose-500/10 px-4 py-3 text-sm text-rose-200 ring-1 ring-inset ring-rose-400/30">{error}</p>}
                    <button type="submit" disabled={saving} className={`${btnPrimary} w-full !py-3`}>{saving ? "Saving…" : "Save settings"}</button>
                </form>
            )}
        </div>
    );
}
