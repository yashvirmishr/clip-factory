import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8756',
        changeOrigin: true,
      },
      // FilmCraft Web is hosted by the backend from the data folder. Keep the
      // browser's Host header so the editor's CSP matches the 5173 origin.
      '/editor': {
        target: 'http://127.0.0.1:8756',
        changeOrigin: false,
      },
    },
  },
  build: {
    target: 'chrome120',
    outDir: 'dist',
    sourcemap: false,
  },
})
