import type { Channel } from "./library";

/**
 * How stocked a channel is for publishing, shown in the dashboard's channel table.
 * channel.counts has: generated (awaiting review), ready (reviewed, not uploaded yet),
 * uploaded, scheduled, published, rejected.
 */
export function readiness(channel: Channel): "low" | "ok" | "full" {
    // Stock = approved clips not yet live. Two slots a day: under 2 won't cover tomorrow, 14 is a week.
    const stock = (channel.counts.ready ?? 0) + (channel.counts.scheduled ?? 0);
    return stock < 2 ? "low" : stock >= 14 ? "full" : "ok";
}
