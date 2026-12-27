import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const api = process.env.RMS_API_PROXY ?? "http://localhost:8000";

export default defineConfig({
  // VITE_BASE serves the app under a path, e.g. /guest/ on the single-address Render demo.
  base: process.env.VITE_BASE ?? "/",
  plugins: [react()],
  server: { proxy: { "/api": api, "/ws": { target: api, ws: true } } },
  test: { environment: "jsdom", setupFiles: ["./src/test-setup.ts"] },
});
