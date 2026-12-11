import { defineConfig, type Plugin } from "vite";

const MIT_TEXT =
  'Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:\n\n' +
  "The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.\n\n" +
  'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.';

/** Legal notice kept in the shipped bundle (the minifier drops other comments). */
const LICENSE_BANNER = `/*!
 * Mocaverse Tools - Liquid Glass effect
 * Includes a TypeScript port of:
 *   liquid-glass-react (https://github.com/rdev/liquid-glass-react)
 *     Copyright 2025 MAX ROVENSKY - MIT License
 *   liquid-glass (https://github.com/shuding/liquid-glass)
 *     Copyright (c) 2025 Shu Ding - MIT License
 *
${MIT_TEXT.split("\n")
  .map((line) => ` * ${line}`.trimEnd())
  .join("\n")}
 */`;

/**
 * Builds the browser code into static/dist/ with stable file names so the
 * Flask templates can reference it via url_for('static', filename='dist/...').
 * The build output is committed, so the Python host needs no Node step.
 */
/** Prepends the notice after minification so it survives in app.js. */
const licenseBanner: Plugin = {
  name: "license-banner",
  enforce: "post",
  generateBundle(_options, bundle) {
    for (const file of Object.values(bundle)) {
      if (file.type === "chunk" && file.isEntry) file.code = `${LICENSE_BANNER}\n${file.code}`;
      else if (file.type === "asset" && file.fileName.endsWith(".css") && typeof file.source === "string")
        file.source = `${LICENSE_BANNER}\n${file.source}`;
    }
  },
};

export default defineConfig({
  plugins: [licenseBanner],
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
