import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The equation-in-movement frame (motion.html) is sandboxed, so its origin is "null":
// its scripts and fonts are asked for from there and need this answer. Any server that
// serves the built app has to answer the same for its files.
const SANDBOXED_FRAME = { origin: /^null$/ };

export default defineConfig({
  // the app, and the page of the sandboxed equation-in-movement frame
  build: {
    rollupOptions: {
      input: { main: "index.html", motion: "motion.html" },
    },
  },
  plugins: [react()],
  server: {
    port: 5173,
    cors: SANDBOXED_FRAME,
    proxy: {
      "/api": "http://localhost:8110",
    },
  },
  preview: { cors: SANDBOXED_FRAME },
});
