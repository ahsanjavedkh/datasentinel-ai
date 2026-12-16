import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// During development (`npm run dev`, port 5173) API calls are forwarded to
// `datasentinel serve` on port 8000. `npm run build` writes web/dist, which
// `datasentinel serve` then serves itself, so production needs no Node.js.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 900 },
});
