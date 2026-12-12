// Fails if the stats join or the "what worked" thresholds drift. Run: node scripts/check-stats.mjs
import assert from "node:assert/strict";
import { byFormula, median, statRows } from "../lib/stats.ts";

assert.equal(median([]), null); assert.equal(median([3, 1, 2]), 2); assert.equal(median([4, 1, 2, 3]), 2.5);
const pub = (url, views) => ({ platform: "youtube", url, views, saves: null, avgViewPct: null, skipRate: null, retention: null, fetchedAt: null });
const stats = [
  { contentId: "a", format: "reel", title: "A", hook: null, hookFormula: "f1", publications: [pub("u1", 10), pub("u2", null)] },
  { contentId: "b", format: "reel", title: null, hook: null, hookFormula: "f1", publications: [pub("u3", 30)] },
  { contentId: "c", format: "reel", title: "C", hook: null, hookFormula: "f2", publications: [pub(null, 99)] },
];
const rows = statRows(stats, [{ url: "u1", destination_id: "d1" }, { url: "u3", destination_id: "d2" }]);
assert.equal(rows.length, 4); assert.equal(rows[0].destId, "d1"); assert.equal(rows[1].destId, null); assert.equal(rows[2].title, "Untitled"); assert.equal(rows[3].destId, null);
assert.deepEqual(byFormula(rows), [{ formula: "f1", n: 2, median: 20 }]); // f2 has one post; the unknown view count is not a zero
console.log("check-stats: all checks passed");
