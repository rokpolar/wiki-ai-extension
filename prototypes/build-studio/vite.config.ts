import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  // Deployed under https://sffwiki.org/build-studio/ with VITE_BASE=/build-studio/
  base: process.env.VITE_BASE ?? '/',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5178,
    proxy: {
      '/api/studio': {
        target: 'http://127.0.0.1:8078',
        changeOrigin: true,
      },
    },
  },
});
