import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const api = process.env.RMS_API_PROXY ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": api, "/ws": { target: api, ws: true } } },
  test: { environment: "jsdom", setupFiles: ["./src/test-setup.ts"] },
});
