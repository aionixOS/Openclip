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

// Research, one index per channel: launches plus the Instagram scout's hooks and memes, read-only (backend/research.py).
export type Stage = "lead" | "source_saved" | "claim_checked";
interface ResearchBase { id: string; url: string; title: string; summary: string; date: string | null; seen: string; traction: string | null }
export interface LaunchItem extends ResearchBase {
    type: "launch"; credibility: { stage: Stage; source_type: string };
    source: string; why_it_matters: string; claim: string; evidence: string; hook: string; stage_date?: string; stage_note?: string;
}
export interface ReelItem extends ResearchBase {
    type: "hook" | "meme"; credibility: { stage: null; source_type: "instagram_sample" };
    creator: string; likes: string | null; shares: string | null;
}
export type ResearchItem = LaunchItem | ReelItem;
export interface ChannelResearch {
    channel: string; items: ResearchItem[];
    libraries: {
        launches: { updated: string; keep: number; max_age_days: number; last_run: { date: string; candidates: number; sources: string[] } } | null;
        trends: { updated: string; labels: { hooks: string; memes: string }; last_run: { reels_viewed: number } } | null;
    };
}
export interface ResearchChannel { channel: string | null; name: string; destination_ids: string[]; launches: boolean; trends: boolean }
export const listResearch = () => req<ResearchChannel[]>("/api/research");
export const getResearch = (channel: string) => req<ChannelResearch>(`/api/research/${channel}`);
