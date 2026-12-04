import { Project, Clip, Settings, CaptionStyle, SystemHealth, InstallJob } from './types';

function getBaseUrl(): string {
    if (typeof window !== 'undefined') {
        const host = window.location.hostname;
        if (host !== 'localhost' && host !== '127.0.0.1') {
            return `https://${host.replace(/^(\d+)-/, '8000-')}`;
        }
    }
    return process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
}

// Every backend call carries the login cookie and the CSRF header the backend requires on cookie-authenticated requests.
export function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set('X-OpenClip-CSRF', '1');
    return fetch(url, { ...init, credentials: 'include', headers });
}

export function getApiBaseUrl(): string {
    return getBaseUrl();
}

export const getProjects = async (): Promise<Project[]> => {
    try {
        const res = await apiFetch(`${getBaseUrl()}/api/projects`, { cache: 'no-store' });
        if (!res.ok) return [];
        return res.json();
    } catch {
        // Backend not running or network error - return empty array
        return [];
    }
};

export const getProject = async (id: string): Promise<Project & { clips: Clip[] }> => {
    const res = await apiFetch(`${getBaseUrl()}/api/projects/${id}`, { cache: 'no-store' });
    if (!res.ok) throw new Error("Project not found");
    return res.json();
};

export const createProject = async (youtube_url: string): Promise<{ project_id: string }> => {
    const res = await apiFetch(`${getBaseUrl()}/api/projects`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({ youtube_url })
    });
    if (!res.ok) throw new Error("Failed to create project");
    return res.json();
};

/** Run a failed or interrupted project again; finished steps are reused. */
export const retryProject = async (id: string): Promise<void> => {
    const res = await apiFetch(`${getBaseUrl()}/api/projects/${id}/retry`, { method: 'POST' });
    if (!res.ok && res.status !== 409) throw new Error("Failed to retry project");
};

export const deleteProject = async (id: string): Promise<void> => {
    const res = await apiFetch(`${getBaseUrl()}/api/projects/${id}`, {
        method: 'DELETE'
    });
    if (!res.ok) throw new Error("Failed to delete project");
};

export async function getSettings(): Promise<Settings> {
    try {
        const res = await apiFetch(`${getBaseUrl()}/api/settings`);
        if (!res.ok) {
            // Return default settings if backend returns error
            return {
                llm_provider: "openai",
                llm_model: "gpt-4o",
                whisper_model: "base",
                caption_style: "viral_word",
                has_api_key: false
            };
        }
        return res.json();
    } catch {
        // Backend not running - return default settings
        return {
            llm_provider: "openai",
            llm_model: "gpt-4o",
            whisper_model: "base",
            caption_style: "viral_word",
            has_api_key: false
        };
    }
}

export async function saveSettings(
    settings: Partial<Settings> & { llm_api_key?: string }
): Promise<void> {
    const res = await apiFetch(`${getBaseUrl()}/api/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings)
    });
    if (!res.ok) throw new Error("Failed to save settings");
}

export async function getCaptionStyles(): Promise<CaptionStyle[]> {
    try {
        const res = await apiFetch(`${getBaseUrl()}/api/caption-styles`);
        if (res.ok) return res.json();
    } catch {
    }
    return [
        {
            key: "none",
            name: "No Captions",
            animation: "word_by_word",
            preview_colors: { text: "#666666", highlight: null, background: null }
        },
        {
            key: "classic_white",
            name: "Classic White",
            animation: "word_by_word",
            preview_colors: { text: "#FFFFFF", highlight: null, background: null }
        },
        {
            key: "tiktok_style",
            name: "TikTok Style",
            animation: "highlight",
            preview_colors: { text: "#FFFFFF", highlight: "#FFFF00", background: null }
        },
        {
            key: "viral_word",
            name: "Viral Word",
            animation: "one_word",
            preview_colors: { text: "#FFFFFF", highlight: null, background: null }
        }
    ];
}

// ---------------------------------------------------------------------------
// System requirements (FFmpeg, yt-dlp, Python packages)
// ---------------------------------------------------------------------------

/** Which requirements are installed. Returns null if the backend isn't reachable. */
export async function getSystemHealth(): Promise<SystemHealth | null> {
    try {
        const res = await apiFetch(`${getBaseUrl()}/api/health`, { cache: 'no-store' });
        if (!res.ok) return null;
        return res.json();
    } catch {
        return null;
    }
}

/** Start installing everything that's missing. */
export async function startSystemInstall(): Promise<InstallJob> {
    const res = await apiFetch(`${getBaseUrl()}/api/system/install`, {
        method: 'POST',
        // Custom header: the backend only accepts installs from the local app
        headers: { 'X-OpenClip-Install': '1' },
    });
    if (!res.ok) throw new Error('Could not start the install');
    const data = await res.json();
    return data.install;
}

export async function getInstallProgress(): Promise<InstallJob> {
    const res = await apiFetch(`${getBaseUrl()}/api/system/install`, { cache: 'no-store' });
    if (!res.ok) throw new Error('Could not read install progress');
    return res.json();
}
