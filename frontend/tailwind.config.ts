import type { Config } from "tailwindcss";

const config: Config = {
    darkMode: "class",
    content: [
        "./pages/**/*.{js,ts,jsx,tsx,mdx}",
        "./components/**/*.{js,ts,jsx,tsx,mdx}",
        "./app/**/*.{js,ts,jsx,tsx,mdx}",
    ],
    theme: {
        extend: {
            fontFamily: {
                display: ["Space Grotesk", "sans-serif"],
                ui: ["var(--font-inter)", "Inter", "system-ui", "sans-serif"],
            },
            // Design-system tokens (app/ds.css). Use as bg-card, text-ink, border-line, ...
            colors: {
                primary: "#2e1ded",
                "accent-purple": "#8b5cf6",
                "bg-dark": "#000000",
                bg: "var(--bg)", side: "var(--side)", panel: "var(--panel)", card: "var(--card)", panel2: "var(--panel2)",
                line: "var(--line)", line2: "var(--line2)", ink: "var(--text)", muted: "var(--muted)",
                accent: "var(--accent)", "on-accent": "var(--on-accent)", "accent-soft": "var(--accent-soft)", "accent-text": "var(--accent-text)",
                bar: "var(--bar)", b1: "var(--b1)", b2: "var(--b2)", b3: "var(--b3)", b4: "var(--b4)",
                good: "var(--good)", warn: "var(--warn)", crit: "var(--crit)", thumb: "var(--thumb)",
            },
            borderRadius: { ctl: "8px", btn: "10px", card: "16px", dlg: "16px" },
            boxShadow: { ds: "var(--shadow)", "ds-sm": "var(--shadow-sm), inset 0 1px 0 var(--hi)" },
            fontSize: {
                hero: ["32px", { lineHeight: "1.1", letterSpacing: "-0.02em", fontWeight: "600" }],
                page: ["26px", { lineHeight: "1.2", letterSpacing: "-0.02em", fontWeight: "600" }],
                cardt: ["15px", { lineHeight: "1.4", fontWeight: "600" }],
                body: ["14px", { lineHeight: "1.5" }],
                meta: ["12.5px", { lineHeight: "1.4" }],
            },
        },
    },
    plugins: [],
};
export default config;
