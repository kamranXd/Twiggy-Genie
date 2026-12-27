import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, /api and /mcp go to the FastAPI backend on port 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/mcp": { target: "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
});
