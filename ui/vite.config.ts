import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";
export default defineConfig({
  plugins: [react(), tailwind()],
  // The CSP only allows fonts from 'self': never inline them as data: URIs.
  build: {
    assetsInlineLimit: (file) => (/\.woff2?$/.test(file) ? false : undefined),
  },
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/graphql": "http://127.0.0.1:8080",
      "/health": "http://127.0.0.1:8080",
      "/media": "http://127.0.0.1:8080",
    },
  },
  test: {
    maxWorkers: 1,
    reporters: ["default", "junit"],
    outputFile: "../.local/frontend-unit.xml",
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test-setup.ts"],
  },
});
