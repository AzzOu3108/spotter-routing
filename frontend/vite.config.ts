import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The Django API runs on port 8000 in development. Proxying /api keeps the browser
// on one origin (no CORS) and keeps every provider key on the server.
const API_TARGET = 'http://localhost:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
  build: {
    rolldownOptions: {
      output: {
        // MapLibre is most of the bundle and changes rarely: a separate chunk stays
        // cached when the app code changes.
        codeSplitting: {
          groups: [{ name: 'maplibre', test: /node_modules[\\/]maplibre-gl/ }],
        },
      },
    },
    // The MapLibre chunk alone is about 1.1 MB (about 300 kB gzipped).
    chunkSizeWarningLimit: 1100,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
  },
})
