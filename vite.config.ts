import { defineConfig } from "vite";

/**
 * Builds the browser code into static/dist/ with stable file names so the
 * Flask templates can reference it via url_for('static', filename='dist/...').
 * The build output is committed, so the Python host needs no Node step.
 */
export default defineConfig({
  publicDir: false,
  build: {
    outDir: "static/dist",
    emptyOutDir: true,
    target: "es2020",
    cssMinify: true,
    sourcemap: false,
    rollupOptions: {
      input: "frontend/src/main.ts",
      output: {
        entryFileNames: "app.js",
        chunkFileNames: "chunk-[name].js",
        assetFileNames: (info) => (info.names?.some((n) => n.endsWith(".css")) ? "app.css" : "[name][extname]"),
      },
    },
  },
});
