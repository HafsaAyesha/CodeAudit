import react from '@vitejs/plugin-react'
import { configDefaults, defineConfig } from 'vitest/config'

// In development the API runs on :8000; proxying /api keeps the session cookie
// first-party, matching production where Vercel rewrites /api to the backend.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: process.env.VITE_API_PROXY ?? 'http://localhost:8000', changeOrigin: true },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/setupTests.ts'],
    exclude: [...configDefaults.exclude, 'tests/e2e/**', 'tests/dummy-api/**'],
  },
})
