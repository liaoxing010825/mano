import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Build output goes to ../web/dist so server.py can serve it from the project.
// Dev server proxies /api to the running mano-alto server on 8800.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../web/dist",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8800",
    },
  },
});
