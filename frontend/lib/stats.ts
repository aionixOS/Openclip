import type { OriginalPublication as Row } from "./originals";

// How each published original did (GET /api/v1/stats, also open to the signed-in UI). One latest row per video; a value not known yet is null.
export type Stat = {
  contentId: string; format: string; title: string | null; hook: string | null; hookFormula: string | null;
  publications: { platform: string; url: string | null; views: number | null; likes: number | null; saves: number | null; avgViewPct: number | null; skipRate: number | null; retention: number[][] | null; fetchedAt: string | null }[];
};
export type StatRow = { key: string; contentId: string; title: string; formula: string | null; platform: string; destId: string | null; views: number | null; saves: number | null; avgViewPct: number | null; skipRate: number | null; curve: number[] | null };

export const median = (xs: number[]) => { if (!xs.length) return null; const s = [...xs].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** One row per published video. The account comes from the video's URL (stats don't carry it); no match = no account, so it only shows under All brands. */
export function statRows(stats: Stat[], originals: Row[]): StatRow[] {
  const dest = new Map(originals.filter((r) => r.url).map((r) => [r.url!, r.destination_id]));
  return stats.flatMap((s) => s.publications.map((p, i) => ({
    key: `${s.contentId}:${i}`, contentId: s.contentId, title: s.title ?? "Untitled", formula: s.hookFormula, platform: p.platform,
    destId: (p.url && dest.get(p.url)) || null, views: p.views, saves: p.saves, avgViewPct: p.avgViewPct, skipRate: p.skipRate, curve: p.retention?.map((pt) => pt[1]) ?? null,
  })));
}

/** Median views by hook formula, only for formulas with at least `min` posts, so one lucky post is not a trend. */
export function byFormula(rows: StatRow[], min = 2) {
  const by = new Map<string, number[]>();
  for (const r of rows) if (r.formula && r.views !== null) by.set(r.formula, [...(by.get(r.formula) ?? []), r.views]);
  return [...by].filter(([, v]) => v.length >= min).map(([formula, v]) => ({ formula, n: v.length, median: median(v)! })).sort((a, b) => b.median - a.median);
}
