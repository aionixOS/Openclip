// Fails if the calendar's week, zone or capacity maths drift. Run: node scripts/check-calendar.mjs (Node 22.6+ strips the types)
import assert from "node:assert/strict";
import { OTHER, buildGrid, calItems, localParts, weekDates } from "../lib/calendar.ts";

assert.deepEqual(weekDates("2026-12-12").slice(0, 1).concat(weekDates("2026-12-12").slice(-1)), ["2026-12-07", "2026-12-13"]); // a Saturday: Monday to Sunday
assert.equal(weekDates("2026-12-13")[0], "2026-12-07"); // Sunday belongs to the week before it ends
assert.equal(weekDates("2026-12-12", 1)[0], "2026-12-14");
assert.deepEqual(localParts("2030-01-02T07:30:00Z", "Asia/Kolkata"), ["2030-01-02", "13:00"]);
assert.deepEqual(localParts("2030-01-02T20:00:00Z", "Asia/Kolkata"), ["2030-01-03", "01:30"]); // crosses midnight

const d = (id, slots, allow_original = 1) => ({ id, slots, allow_original, timezone: "Asia/Kolkata" });
const dests = [d("a", "12:00,18:00"), d("b", "12:00,18:00,21:00"), d("c", "13:00", 0)];
const row = (destination_id, publish_at, status = "approved", content_id = "x") => ({ destination_id, publish_at, status, title: "T", content_id });
const days = weekDates("2030-01-02");
const items = calItems([row("a", "2030-01-02T06:30:00Z"), row("b", "2030-01-02T06:30:00Z"), row("a", "2030-01-02T12:30:00Z", "rejected"), row("a", null), row("a", "2030-01-02T01:30:00Z", "published", "y")],
  [{ destination_id: "b", status: "scheduled", scheduled_at: "2030-01-02 18:00", title: "Clip" }], dests);
assert.equal(items.length, 4); // rejected and untimed rows have no slot
const g = buildGrid(items, dests, days, "2030-01-02 15:00");
assert.deepEqual(g.times, ["12:00", "18:00", "21:00", OTHER]); // c doesn't take originals, so its 13:00 is no row; the 07:00 post sits off-slot
const noon = g.cells.get("2030-01-02 12:00");
assert.equal(noon.cap, 2); assert.equal(noon.used, 2); assert.equal(noon.chips.length, 1); assert.deepEqual(noon.chips[0].destIds, ["a", "b"]); // one post, two accounts
assert.equal(noon.past, true); assert.equal(g.cells.get("2030-01-02 18:00").past, false);
assert.equal(g.cells.get("2030-01-02 21:00").cap, 1);
const other = g.cells.get(`2030-01-02 ${OTHER}`); assert.equal(other.chips[0].time, "07:00"); assert.equal(other.cap, 0); assert.equal(other.past, false); // today is not past
assert.deepEqual(g.day[2], { filled: 3, total: 5 }); // Wed: 2 at noon + 1 clip at 18:00 of 2+2+1
console.log("check-calendar: all checks passed");
