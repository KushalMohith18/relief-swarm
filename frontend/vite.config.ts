import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Builds into the FastAPI static dir; dev server proxies the API to the running backend.
export default defineConfig({
  plugins: [react()],
  base: "/static/",
  build: { outDir: "../app/static", emptyOutDir: true, sourcemap: false },
  server: { port: 5173, proxy: { "/api": "http://localhost:8765" } },
  test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"], css: false, testTimeout: 30000 },
});
