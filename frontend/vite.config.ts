/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

// @monaco-editor/loader ships a jsDelivr default for `paths.vs`. It is never used because src/lib/monaco.ts hands the
// loader a locally bundled monaco instance, but air-gapped builds must not even reference a CDN.
function stripMonacoCdn(): Plugin {
  return {
    name: "strip-monaco-cdn",
    enforce: "pre",
    transform(code, id) {
      if (!id.replaceAll("\\", "/").includes("@monaco-editor/loader")) return null;
      return { code: code.replace(/https:\/\/cdn\.jsdelivr\.net\/npm\/monaco-editor@[^'"]*/g, "/monaco-not-used"), map: null };
    },
  };
}

export default defineConfig({
  plugins: [stripMonacoCdn(), react()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  server: {
    port: 5173,
    proxy: { "/api": { target: process.env.VITE_API_PROXY ?? "http://localhost:8000", changeOrigin: false } },
  },
  build: {
    sourcemap: false,
    chunkSizeWarningLimit: 4000,
    rollupOptions: { output: { manualChunks: { monaco: ["monaco-editor"], charts: ["recharts"] } } },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
