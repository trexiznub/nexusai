import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev: `npm run dev` proxies /api to the local backend so the app is same-origin.
// Daily use: `npm run build`, then the backend serves frontend/dist itself.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  build: { target: "safari16", chunkSizeWarningLimit: 900 },
});
