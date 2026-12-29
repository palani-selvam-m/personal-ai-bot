import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    // Keep the browser's Host header: the backend uses it to tell local use from a tunnel.
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
    allowedHosts: [".ngrok-free.app", ".ngrok-free.dev", ".ngrok.app"],
  },
});
