import { getApiBaseUrl } from "./api";
import { Destination, req } from "./library";

// Creative Studio deliveries ("originals"): see backend/originals.py and docs/contracts/CREATIVE-STUDIO-CONTRACT.md.
export type OriginalStatus = "awaiting_approval" | "approved" | "uploading" | "published" | "failed_retryable" | "failed_terminal" | "rejected" | "set_aside";
export type Privacy = "private" | "unlisted" | "public";

export interface RightsAsset {
    use: string;
    verdict: string;
    source: string;
    refId?: string;
    rights?: string;
    licence?: string | null;
    holder?: string | null;
}

export interface Rights {
    publishable: boolean;
    commercial: boolean;
    reasons: string[];
    assets: RightsAsset[];
    attribution: string[];
    syntheticMedia: boolean;
}

export type Format = "reel" | "post" | "story" | "carousel";

// a track from Instagram's music library (backend instagram.audio_search); volumes 1-100
export interface Track { audio_id: string; title: string; artist: string; duration_ms?: number | null; link?: string }
export interface ChosenTrack { audio_id: string; title: string; artist: string; audio_volume: number; video_volume: number }

export interface OriginalPublication {
    id: string;
    content_id: string;
    destination_id: string;
    destination_name: string | null;
    yt_channel_title: string | null;
    ig_username: string | null;
    platform: string;
    status: OriginalStatus;
    title: string;
    description: string;
    caption: string;
    hashtags: string[];
    tags: string[];
    privacy: Privacy;
    publish_at: string | null;
    trial: boolean; // Instagram only: a Trial Reel, shown to non-followers first
    approved: boolean;
    approved_by: string | null;
    approved_at: string | null;
    rejected_by: string | null;
    rejected_at: string | null;
    url: string;
    error: string | null;
    attempts: number;
    has_thumbnail: boolean;
    format: Format;
    pieces: string[]; // file extension of each piece in order: one for all but a carousel
    audio: ChosenTrack | null;
    hook: string | null;
    rights: Rights;
    file: { durationS: number; width: number; height: number; bytes: number };
    youtube_description: string;
    instagram_caption: string | null;
    problems: string[];
    created_at: string;
    updated_at: string;
}

export type CopyInput = Pick<OriginalPublication, "title" | "description" | "caption" | "hashtags" | "tags" | "privacy" | "publish_at" | "trial">;

export const listOriginals = () => req<OriginalPublication[]>(`/api/originals`);
export const editOriginal = (id: string, body: CopyInput) =>
    req<OriginalPublication>(`/api/originals/${id}`, { method: "PUT", body: JSON.stringify(body) });
export const approveOriginal = (id: string) => req<OriginalPublication>(`/api/originals/${id}/approve`, { method: "POST" });
// the review screen's actions: approve into the next slot, take an approval back, put a delivery on hold and bring it back
export const approveInSlot = (id: string) => req<OriginalPublication>(`/api/originals/${id}/approve`, { method: "POST", body: JSON.stringify({ slot: true }) });
export const unapproveOriginal = (id: string, publish_at: string | null) =>
    req<OriginalPublication>(`/api/originals/${id}/unapprove`, { method: "POST", body: JSON.stringify({ publish_at }) });
export const setAsideOriginal = (id: string, reason = "") =>
    req<OriginalPublication>(`/api/originals/${id}/set-aside`, { method: "POST", body: JSON.stringify({ reason }) });
export const restoreOriginal = (id: string) => req<OriginalPublication>(`/api/originals/${id}/restore`, { method: "POST" });
/** Petals holding a slot in [since, until) (local dates YYYY-MM-DD); scheduled_at is the destination's own wall-clock. */
export const listPetalSlots = (since: string, until: string) => req<{ destination_id: string; status: string; scheduled_at: string; title: string }[]>(`/api/calendar/petals?since=${since}&until=${until}`);
export const nextSlot = (destId: string) => req<{ publish_at: string }>(`/api/originals/next-slot/${destId}`);
export const rejectOriginal = (id: string, reason: string) =>
    req<OriginalPublication>(`/api/originals/${id}/reject`, { method: "POST", body: JSON.stringify({ reason }) });
export const originalVideoUrl = (id: string, i = 0) => `${getApiBaseUrl()}/api/originals/${id}/video${i ? `?i=${i}` : ""}`;
export const setOriginalAudio = (id: string, track: ChosenTrack | null) =>
    req<OriginalPublication>(`/api/originals/${id}/audio`, { method: "PUT", ...(track ? { body: JSON.stringify(track) } : {}) });
// Meta leaves on_platform_audio_preview_link out for most tracks, but every audio_id has this page (checked 2026-12-09)
export const listenUrl = (t: { audio_id: string; link?: string | null }) => t.link || `https://www.instagram.com/reels/audio/${t.audio_id}/`;
export const searchAudio = (destId: string, q = "") => req<Track[]>(`/api/instagram/${destId}/audio${q ? `?q=${encodeURIComponent(q)}` : ""}`);
// the tracks Content Garden saved when someone browsed or searched for this account; ponytail: filters the whole library client-side, add ?destination= when it grows
export const savedAudio = (destId: string) =>
    req<(Track & { destination_id: string })[]>("/api/instagram/audio/library").then((all) => all.filter((t) => t.destination_id === destId));
export const originalThumbUrl = (id: string) => `${getApiBaseUrl()}/api/originals/${id}/thumb`;
export const replaceOriginalThumb = (id: string, file: File) =>
    req<OriginalPublication>(`/api/originals/${id}/thumb`, { method: "PUT", body: file, headers: { "Content-Type": file.type } });
export const setDestinationOriginals = (id: string, allow_original: boolean, monetised: boolean) =>
    req<Destination>(`/api/destinations/${id}/originals`, { method: "PUT", body: JSON.stringify({ allow_original, monetised }) });
