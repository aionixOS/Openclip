import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["*"],
  // A second dev server (e.g. against a dev backend) needs its own build dir
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // Old addresses keep working. /library, /channels and /settings are new pages that kept their path; the old ones live under /legacy.
  async redirects() {
    const to = (source: string, destination: string) => ({ source, destination, permanent: false });
    return [
      to("/originals", "/content"), to("/production", "/automations"), to("/style-library", "/library?tab=styles"), to("/research", "/library?tab=research"),
      to("/trends", "/library?tab=research"), to("/projects", "/"), to("/create", "/"), to("/project/:id", "/"),
    ];
  },
};

export default nextConfig;
