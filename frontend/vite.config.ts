import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // API_URL is set by docker-compose; local `npm run dev` falls back to the host backend.
    proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" },
    watch: { usePolling: process.env.VITE_USE_POLLING === "true" },
  },
})
