import { apiFetch, getApiBaseUrl } from "./api";

export type ReviewStatus = "generated" | "ready" | "needs_edit" | "rejected";
export type PublicationStatus = "not_uploaded" | "uploaded" | "scheduled" | "published" | "failed";
export type ClipStatus = ReviewStatus | Exclude<PublicationStatus, "not_uploaded">;

export interface Publication {
    id: string;
    clip_id: string;
    destination_id: string;
    destination_name: string;
    status: PublicationStatus;
    upload_date: string | null;
    url: string;
    platform_video_id: string;
    notes: string;
    scheduled_at: string | null;
    error: string | null;
    upload_state: string;
    upload_progress: number;
    attempts: number;
    next_attempt_at: string | null;
    updated_at: string;
}

export interface LibraryClip {
    id: string;
    project_id: string;
    channel_id: string | null;
    channel_name: string | null;
    title: string;
    hook: string | null;
    description: string;
    hashtags: string[];
    keywords: string[];
    reason: string;
    viral_score: number | null;
    duration: number;
    start_time: number;
    layout_mode: string | null;
    abs_path: string | null;
    file_exists: boolean;
    thumbnail_path: string | null;
    review_status: ReviewStatus;
    status: ClipStatus;
    publications: Publication[];
    source_title: string | null;
    source_url: string;
    source_kind: string | null;
    created_at: string;
    updated_at: string | null;
    strategy: string;
    moment_score: number | null;
    moment_type: string | null;
    scores: Record<string, number>;
    warnings: { level: "high" | "medium"; message: string }[];
    risk_ack: boolean;
    edit_notes: Record<string, unknown>;
    audio_note: string | null;
    approval_problems: string[];
    review_verdict: { verdict: "approve" | "reject" | "revise"; reasons: string[]; by: string; at: string; current: boolean } | null;
    recommended: boolean; // reviewer said approve, clip unchanged since, and every approval check passes
    engagement: { source: "chat" | "heatmap"; ok: boolean; note: string; ratio?: number; value?: number; pct?: number } | null; // what the audience did at this moment
}

export interface Channel {
    id: string;
    slug: string;
    name: string;
    youtube_url: string;
    title_filter: string;
    active: boolean;
    record_live: boolean;
    live_minutes: number;
    max_videos_per_run: number;
    clips_per_video: number;
    caption_style: string;
    output_dir: string;
    notes: string;
    copy_style: string;
    exclude_filter: string;
    counts: Record<ClipStatus, number>;
    total_clips: number;
    usage_rights: UsageRights;
    usage_rights_evidence: string;
    usage_rights_by: string;
    usage_rights_at: string | null;
    usage_rights_terms: string; // JSON CampaignTerms when usage_rights is "campaign"
}

export type UsageRights = "none" | "permission" | "licensed" | "own" | "campaign" | "cc_by";
export type CampaignPlatform = "youtube" | "tiktok" | "instagram" | "x";
export interface CampaignInput {
    name: string; url: string; joined: boolean; scope: string; scope_pattern: string;
    platforms: CampaignPlatform[]; streams_only: boolean; rules: string; rules_checked: boolean; screenshot: string; // data URL, "" keeps the one on file
}
export type CampaignTerms = Omit<CampaignInput, "screenshot"> & { screenshot: { path: string; sha256: string; saved_at: string } };
export type ChannelInput = Omit<Channel, "id" | "slug" | "counts" | "total_clips" | "usage_rights" | "usage_rights_evidence" | "usage_rights_by" | "usage_rights_at" | "usage_rights_terms">;

export interface Destination {
    id: string;
    name: string;
    url: string;
    slots: string;
    strategy: string;
    timezone: string;
    yt_channel_title: string | null;
    platform: "youtube" | "instagram" | "threads";
    ig_username: string | null; // the connected Instagram or Threads account (Meta destinations)
    allow_original: number; // Creative Studio originals may be uploaded here (0/1, set by a person)
    monetised: number;      // refuses originals not cleared for commercial use (0/1)
}

export interface StrategyInfo {
    key: string;
    label: string;
    min_score: number;
    max_clips: number;
    length: [number, number];
    layout: string;
    burn_hook: boolean;
    sfx: boolean;
    weights: Record<string, number>;
}

export interface PublisherStatus {
    client_configured: boolean;
    configured: boolean;
    redirect_uri: string;
    destinations: { id: string; name: string; connected: boolean; yt_channel_title: string | null; yt_refresh_expires_at: string | null }[];
}

export interface Route {
    channel_id: string;
    destination_id: string;
    include_filter: string | null; // null = the channel's title filter, "" = every title
    exclude_filter: string;
}

export type RouteFilters = Record<string, { include: string | null; exclude: string }>;

export interface ProductionStatus {
    enabled: boolean;
    time: string;
    next_run_at: string | null;
    queued: number;
    failed: number;
    running: boolean;
    current_job: { id: string; title: string | null; status: string; started_at: string } | null;
    last_run: Run | null;
}

export interface Run {
    id: string;
    run_date: string;
    trigger: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    summary: string;
}

export interface Job {
    id: string;
    title: string | null;
    youtube_url: string;
    status: string;
    kind: string | null;
    error: string | null;
    channel_name: string | null;
    clip_count: number;
    created_at: string;
    queued_at: string | null;
    started_at: string | null;
    finished_at: string | null;
}

export interface Dashboard {
    active_channels: number;
    total_clips: number;
    totals: Record<ClipStatus, number>;
    failed_jobs: number;
    channels: Channel[];
    production: ProductionStatus;
}

export async function req<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await apiFetch(`${getApiBaseUrl()}${path}`, {
        cache: "no-store",
        ...init,
        headers: init?.body ? { "Content-Type": "application/json", ...init?.headers } : init?.headers,
    });
    if (!res.ok) {
        let detail = `${res.status} ${res.statusText}`;
        try {
            const body = await res.json();
            if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
        } catch { /* non-JSON error body */ }
        throw new Error(detail);
    }
    return res.json();
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const videoUrl = (id: string) => `${getApiBaseUrl()}/api/library/clips/${id}/video`;
export const thumbUrl = (id: string) => `${getApiBaseUrl()}/api/library/clips/${id}/thumb`;

export const listClips = (params: Record<string, string>) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return req<LibraryClip[]>(`/api/library/clips${q ? `?${q}` : ""}`);
};
export const getClip = (id: string) => req<LibraryClip>(`/api/library/clips/${id}`);
export const patchClip = (id: string, body: Partial<Pick<LibraryClip, "review_status" | "title" | "description" | "hashtags" | "keywords" | "risk_ack">>) =>
    req<LibraryClip>(`/api/library/clips/${id}`, json("PATCH", body));
export const bulkStatus = (clip_ids: string[], review_status: ReviewStatus) =>
    req<{ updated: number; skipped: Record<string, string[]> }>(`/api/library/clips/bulk-status`, json("POST", { clip_ids, review_status }));
// approved in principle, held back until it gets the fixes; the edit pass burns what it can (hook, logo)
export const markNeedsEdit = (id: string, fixes: string[], note: string) =>
    req<LibraryClip>(`/api/library/clips/${id}/needs-edit`, json("POST", { fixes, note }));
export const setPublication = (clipId: string, destId: string, body: Pick<Publication, "status" | "url" | "platform_video_id" | "notes"> & { upload_date?: string | null; scheduled_at?: string | null }) =>
    req<LibraryClip>(`/api/library/clips/${clipId}/publications/${destId}`, json("PUT", body));
export const revealClip = (id: string) => req<{ path: string }>(`/api/library/clips/${id}/reveal`, { method: "POST" });

export const listChannels = () => req<Channel[]>(`/api/channels`);
export const createChannel = (body: ChannelInput) => req<Channel>(`/api/channels`, json("POST", body));
export const updateChannel = (id: string, body: ChannelInput) => req<Channel>(`/api/channels/${id}`, json("PUT", body));
export const setRights = (id: string, usage_rights: UsageRights, evidence: string, campaign?: CampaignInput) =>
    req<Channel>(`/api/channels/${id}/rights`, json("PUT", { usage_rights, evidence, campaign }));

export const listDestinations = () => req<Destination[]>(`/api/destinations`);
export const createDestination = (name: string, url = "", slots = "12:00,18:00", platform: Destination["platform"] = "youtube") => req<Destination>(`/api/destinations`, json("POST", { name, url, slots, platform }));
export const updateDestination = (d: Destination) => req<Destination>(`/api/destinations/${d.id}`, json("PUT", { name: d.name, url: d.url, slots: d.slots, strategy: d.strategy, timezone: d.timezone, platform: d.platform }));
// Instagram: the token from Meta's App Dashboard is pasted here by a person; it never comes back to the browser
export const connectInstagram = (destId: string, access_token: string, ig_user_id?: string) => req<{ connected: boolean; username: string }>(`/api/instagram/${destId}/token`, json("POST", { access_token, ig_user_id: ig_user_id || undefined }));
export const disconnectInstagram = (destId: string) => req<{ connected: boolean }>(`/api/instagram/${destId}/token`, { method: "DELETE" });
export const listStrategies = () => req<StrategyInfo[]>(`/api/strategies`);
export const getPublisherStatus = () => req<PublisherStatus>(`/api/publisher/status`);
export const connectUrl = (destId: string) => `${getApiBaseUrl()}/api/destinations/${destId}/connect`;
// the logo the edit pass burns onto "Needs edit" petals: the channel's own picture (fetch) or any image you upload
export const logoUrl = (destId: string) => `${getApiBaseUrl()}/api/destinations/${destId}/logo`;
export const fetchLogo = (destId: string) => req<{ success: boolean }>(`/api/destinations/${destId}/logo/fetch`, { method: "POST" });
export const uploadLogo = (destId: string, file: File) =>
    req<{ success: boolean }>(`/api/destinations/${destId}/logo`, { method: "PUT", body: file, headers: { "Content-Type": file.type || "application/octet-stream" } });
export const disconnectDestination = (destId: string) => req<{ success: boolean }>(`/api/destinations/${destId}/disconnect`, { method: "POST" });
export const retryPublication = (clipId: string, destId: string) => req<LibraryClip>(`/api/library/clips/${clipId}/publications/${destId}/retry`, { method: "POST" });
export const listRoutes = () => req<Route[]>(`/api/routes`);
export const setRoutes = (channelId: string, destination_ids: string[], filters: RouteFilters = {}) =>
    req<Route[]>(`/api/channels/${channelId}/routes`, json("PUT", { destination_ids, filters }));
export const deleteDestination = (id: string) => req<{ success: boolean }>(`/api/destinations/${id}`, { method: "DELETE" });

export const getDashboard = () => req<Dashboard>(`/api/dashboard`);
export const getProductionStatus = () => req<ProductionStatus>(`/api/production/status`);
export const getProductionConfig = () => req<{ enabled: boolean; time: string }>(`/api/production/config`);
export const setProductionConfig = (enabled: boolean, time: string) => req<{ enabled: boolean; time: string }>(`/api/production/config`, json("PUT", { enabled, time }));
export const runNow = () => req<{ run_id: string; queued: number; summary: string[] }>(`/api/production/run`, { method: "POST" });
export const listJobs = () => req<Job[]>(`/api/production/jobs`);
export const listRuns = () => req<Run[]>(`/api/production/runs`);
export const retryJob = (id: string) => req<{ success: boolean }>(`/api/production/jobs/${id}/retry`, { method: "POST" });

export const STATUS_META: Record<ClipStatus | PublicationStatus, { label: string; dot: string; chip: string }> = {
    generated: { label: "Needs review", dot: "bg-slate-400", chip: "bg-slate-500/15 text-slate-300 ring-slate-400/25" },
    ready: { label: "Approved", dot: "bg-violet-400", chip: "bg-violet-500/15 text-violet-300 ring-violet-400/30" },
    needs_edit: { label: "Needs edit", dot: "bg-orange-400", chip: "bg-orange-500/15 text-orange-300 ring-orange-400/30" },
    rejected: { label: "Rejected", dot: "bg-slate-500", chip: "bg-white/[0.04] text-slate-400 ring-white/10" },
    not_uploaded: { label: "Not uploaded", dot: "bg-slate-600", chip: "bg-white/5 text-slate-400 ring-white/10" },
    uploaded: { label: "Uploaded", dot: "bg-sky-400", chip: "bg-sky-500/15 text-sky-300 ring-sky-400/30" },
    scheduled: { label: "Scheduled", dot: "bg-amber-400", chip: "bg-amber-500/15 text-amber-300 ring-amber-400/30" },
    published: { label: "Published", dot: "bg-emerald-400", chip: "bg-emerald-500/15 text-emerald-300 ring-emerald-400/30" },
    failed: { label: "Failed", dot: "bg-red-500", chip: "bg-red-500/15 text-red-300 ring-red-400/30" },
};

export const CLIP_STATUSES: ClipStatus[] = ["generated", "ready", "needs_edit", "scheduled", "uploaded", "published", "failed", "rejected"];
export const PUBLICATION_STATUSES: PublicationStatus[] = ["not_uploaded", "scheduled", "uploaded", "published", "failed"];

export const fmtDuration = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
export const fmtDate = (s: string | null) =>
    s ? new Date(s.replace(" ", "T")).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—";

export function publishText(c: Pick<LibraryClip, "title" | "description" | "hashtags" | "keywords">): string {
    return `${c.title}\n\n${c.description}\n\n${c.hashtags.join(" ")}\n\nKeywords: ${c.keywords.join(", ")}`;
}
