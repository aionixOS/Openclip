import type { Destination } from "./library";
import type { OriginalPublication as Row } from "./originals";

type Petal = { destination_id: string; status: string; scheduled_at: string; title: string };
export type CalStatus = "scheduled" | "uploading" | "published" | "failed";
/** One account's post or clip in one slot. `date`/`time` are the destination's own wall-clock. */
export type CalItem = { destId: string; date: string; time: string; title: string; kind: "post" | "clip"; status: CalStatus; postId?: string };
export type Chip = { key: string; time: string; title: string; destIds: string[]; kind: CalItem["kind"]; status: CalStatus; postId?: string };
export type Cell = { chips: Chip[]; used: number; cap: number; past: boolean };

/** An instant as a destination's wall clock: ["2030-01-02", "13:00"]. */
export function localParts(iso: string | Date, tz: string): [string, string] {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return [`${p.year}-${p.month}-${p.day}`, `${p.hour}:${p.minute}`];
}

/** Monday to Sunday of the week `offset` weeks from the one holding `today` (YYYY-MM-DD). */
export function weekDates(today: string, offset = 0): string[] {
  const d = new Date(`${today}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7) + offset * 7);
  return Array.from({ length: 7 }, (_, i) => new Date(d.getTime() + i * 864e5).toISOString().slice(0, 10));
}

const OF: Partial<Record<Row["status"], CalStatus>> = { approved: "scheduled", uploading: "uploading", published: "published", failed_retryable: "failed", failed_terminal: "failed" };

/** Approved posts (UTC publish_at, read in each destination's zone) plus petals (already local). Rows without a time have no slot to show. */
export function calItems(rows: Row[], petals: Petal[], dests: Destination[]): CalItem[] {
  const tz = new Map(dests.map((d) => [d.id, d.timezone]));
  const out: CalItem[] = [];
  for (const r of rows) {
    const status = OF[r.status], zone = tz.get(r.destination_id);
    if (!status || !r.publish_at || !zone) continue;
    const [date, time] = localParts(r.publish_at, zone);
    out.push({ destId: r.destination_id, date, time, title: r.title, kind: "post", status, postId: r.content_id });
  }
  for (const p of petals) out.push({ destId: p.destination_id, date: p.scheduled_at.slice(0, 10), time: p.scheduled_at.slice(11, 16), title: p.title, kind: "clip", status: p.status === "published" ? "published" : "scheduled" });
  return out;
}

export const OTHER = "other";

/** Slot times as rows, every day as a column; anything held at a time that is no account's slot (a post that went out at once) goes in an "other" row.
 *  A slot's capacity is how many accounts post at that time. nowKey is "YYYY-MM-DD HH:MM" in the calendar's zone. */
export function buildGrid(items: CalItem[], dests: Destination[], days: string[], nowKey: string) {
  const takers = dests.filter((d) => d.allow_original);
  const slotsOf = (d: Destination) => d.slots.split(",").map((t) => t.trim()).filter(Boolean);
  const times = [...new Set(takers.flatMap(slotsOf))].sort();
  const slotOf = (i: CalItem) => (times.includes(i.time) ? i.time : OTHER);
  const inWeek = items.filter((i) => days.includes(i.date));
  const rows = inWeek.some((i) => slotOf(i) === OTHER) ? [...times, OTHER] : times;
  const cells = new Map<string, Cell>();
  const day = days.map(() => ({ filled: 0, total: 0 }));
  days.forEach((date, di) => rows.forEach((row) => {
    const cap = row === OTHER ? 0 : takers.filter((d) => slotsOf(d).includes(row)).length;
    const here = inWeek.filter((i) => i.date === date && slotOf(i) === row);
    const by = new Map<string, Chip>();
    for (const i of here) {
      const key = `${i.postId ?? `${i.kind}:${i.destId}:${i.title}`}@${i.time}`;
      const c = by.get(key);
      if (c) c.destIds.push(i.destId); else by.set(key, { key, time: i.time, title: i.title, destIds: [i.destId], kind: i.kind, status: i.status, postId: i.postId });
    }
    cells.set(`${date} ${row}`, { chips: [...by.values()], used: here.length, cap, past: row === OTHER ? date < nowKey.slice(0, 10) : `${date} ${row}` < nowKey });
    day[di].total += cap; day[di].filled += Math.min(here.length, cap);
  }));
  return { times: rows, cells, day };
}
