import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The operator API runs on :8000. Proxy /api (REST + WebSocket) so the dev app is
// same-origin — the session cookie just works, no CORS needed.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        ws: true,
      },
    },
  },
});
