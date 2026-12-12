// Fails if the light theme blocks drift apart, or a text/background pair drops below WCAG AA.
// Run: node scripts/check-tokens.mjs
import { readFileSync } from "node:fs";
const css = readFileSync(new URL("../app/ds.css", import.meta.url), "utf8");
const block = (sel) => {
  const i = css.indexOf(sel + " {");
  const body = css.slice(css.indexOf("{", i) + 1, css.indexOf("}", i));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
};
const dark = block(":root, [data-theme=\"dark\"]"), light = block("[data-theme=\"light\"]"), auto = block("  [data-theme=\"auto\"]");
const lum = (hex) => { const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
let fail = 0;
const say = (ok, msg) => { if (!ok) fail++; console.log((ok ? "ok   " : "FAIL ") + msg); };
const same = Object.keys(light).every((k) => light[k] === auto[k]) && Object.keys(light).length === Object.keys(auto).length;
say(same, "light and auto token blocks are identical");
say(Object.keys(dark).length === Object.keys(light).length, `dark/light define the same ${Object.keys(dark).length} tokens`);
// text pairs need 4.5:1; fills carrying meaning with an adjacent word are checked at 3:1 and reported only
const text = [["text", "bg"], ["text", "card"], ["muted", "bg"], ["muted", "card"], ["muted", "panel2"], ["accent-text", "card"], ["on-accent", "accent"], ["text", "panel2"]];
for (const [name, t] of [["dark", dark], ["light", light]]) {
  for (const [fg, bg] of text) { const r = ratio(t[fg], t[bg]); say(r >= 4.5, `${name}: ${fg} on ${bg} ${r.toFixed(2)}:1 (AA text 4.5)`); }
  for (const fg of ["accent", "good", "warn", "crit"]) { const r = ratio(t[fg], t.card); console.log(`info ${name}: ${fg} icon/fill on card ${r.toFixed(2)}:1 (3:1 wanted; always paired with a word)`); }
}
process.exit(fail ? 1 : 0);
