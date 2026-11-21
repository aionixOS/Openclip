import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["*"],
  // A second dev server (e.g. against a dev backend) needs its own build dir
  distDir: process.env.NEXT_DIST_DIR || ".next",
};

export default nextConfig;
