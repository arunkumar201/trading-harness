import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv, type ProxyOptions } from "vite";
import { defineConfig } from "vitest/config";

const PORT = 3100;

/**
 * In development the browser talks only to Vite, and Vite passes API calls on. If HARNESS_API_TOKEN is set,
 * Vite adds it here, on the server side. It has no VITE_ prefix, so it can never end up in the bundle.
 */
function apiProxy(target: string, token: string | undefined): Record<string, ProxyOptions> {
  const options: ProxyOptions = {
    target,
    changeOrigin: false,
    ...(token ? { headers: { Authorization: `Bearer ${token}` } } : {}),
  };
  return { "/api": options, "/healthz": options, "/readyz": options };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "HARNESS_");
  const proxy = apiProxy(env.HARNESS_API_URL ?? "http://127.0.0.1:8000", env.HARNESS_API_TOKEN);
  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
    server: { port: PORT, strictPort: true, proxy },
    preview: { port: PORT, strictPort: true, proxy },
    build: { target: "es2023", sourcemap: "hidden" },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      restoreMocks: true,
    },
  };
});
