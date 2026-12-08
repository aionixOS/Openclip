import { req } from "./library";

// Niche trends per upload channel: see backend/trends.py. Refreshing spends YouTube quota under its own daily cap.
export interface TrendVideo {
    id: string; title: string; channel: string; url: string; views: number; age_h: number; views_per_h: number;
    live_now: boolean; viewers: number; outlier: number | null; tracked_channel_id: string | null;
}
export interface TrendResults {
    fetched_at: string; keywords: string[]; notes: string[];
    taking_off: TrendVideo[]; live: TrendVideo[]; formats: TrendVideo[]; hashtags: { tag: string; score: number }[];
}
export interface ChannelTrends { destination_id: string; name: string; platform: string; keywords: string; results: TrendResults | null }

const body = (method: string, b: unknown): RequestInit => ({ method, body: JSON.stringify(b) });
export const listTrends = () => req<ChannelTrends[]>("/api/trends");
export const setTrendKeywords = (destId: string, keywords: string) => req<{ keywords: string }>(`/api/trends/${destId}/keywords`, body("PUT", { keywords }));
export const refreshTrends = (destId: string) => req<TrendResults>(`/api/trends/${destId}/refresh`, { method: "POST" });
export const queueTrend = (video_id: string) => req<{ queued: string[] }>("/api/trends/queue", body("POST", { video_id }));

// Trend libraries, one per channel: the weekly Instagram scout's newest hooks and memes, read-only (backend/trends.py).
interface LibraryReel { url: string; creator: string; seen: string; posted: string; likes: string | null; shares: string | null }
export interface LibraryHook extends LibraryReel { opening: string; hook_source: string; formula: string }
export interface LibraryMeme extends LibraryReel { format: string; why_it_works: string; source_clip: string }
export interface TrendLibrary {
    channel: string; labels: { hooks: string; memes: string }; updated: string;
    last_run: { date: string; reels_viewed: number; queries: string[] }; hooks: LibraryHook[]; memes: LibraryMeme[];
}
export interface LibraryChannel { channel: string; name: string; destination_id: string | null; ready: boolean }
export const listTrendLibraries = () => req<LibraryChannel[]>("/api/trends/library");
export const getTrendLibrary = (channel: string) => req<TrendLibrary>(`/api/trends/library/${channel}`);
