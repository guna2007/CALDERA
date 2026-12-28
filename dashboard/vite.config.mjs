import { defineConfig } from "vite";
import { fileURLToPath } from "node:url";
function api(name, port) {
  return {
    target: "http://127.0.0.1:" + port,
    rewrite: (path) => path.slice("/api/".length + name.length),
  };
}
export default defineConfig(({ mode }) => {
  const live = mode === "live";
  return {
    base: "./",
    publicDir: false,
    resolve: {
      alias: {
        "@mode": fileURLToPath(
          new URL(
            live ? "./src/live.tsx" : "./src/replay.tsx",
            import.meta.url,
          ),
        ),
      },
    },
    build: { outDir: live ? "dist/live" : "dist/replay" },
    server: {
      proxy: live
        ? {
            "/api/gateway": api("gateway", 8000),
            "/api/feedback": api("feedback", 8001),
          }
        : undefined,
    },
  };
});
