import { defineConfig } from "vitest/config";

import { runtimeDependencies } from "./scripts/runtime-dependencies.mjs";

export default defineConfig({
  plugins: [runtimeDependencies()],
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    clearMocks: true,
  },
  build: {
    outDir: "../datakeel/web_dist",
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Collect component styles before the global overrides in src/styles.css.
          if (id.endsWith(".css") && !id.endsWith("/src/styles.css"))
            return "component-styles";
          // Both renderers use CommonJS interop. Keep it with the shell's React runtime.
          if (
            id === "\0commonjsHelpers.js" ||
            /\/node_modules\/(react|react-dom|scheduler)\//.test(id)
          )
            return "vendor-react";
          // Rollup includes Konva and the custom reconciler with the labeling renderer.
          if (id.includes("/node_modules/react-konva/")) return "vendor-canvas";
        },
      },
    },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
