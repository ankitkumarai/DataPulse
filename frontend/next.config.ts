import type { NextConfig } from "next";

const backend = process.env.API_BASE_URL || "http://127.0.0.1:8000";
if (backend && !/^https?:\/\/[^\s]+$/.test(backend)) {
  throw new Error("API_BASE_URL must be an HTTP(S) origin.");
}
const config: NextConfig = {
  devIndicators: false,
  poweredByHeader: false,
  async rewrites() {
    return [
      {
        source: "/api/backend/:path*",
        destination: `${backend.replace(/\/$/, "")}/:path*`,
      },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};
export default config;
