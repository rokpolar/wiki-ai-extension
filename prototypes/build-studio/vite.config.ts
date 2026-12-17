import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Optional: point the dev server at the deployed API (read-only), e.g.
//   STUDIO_API_TARGET=https://sffwiki.org npm run dev
// Production serves the API under /build-studio/api/studio. Non-GET requests are
// rejected locally so a dev session can never write to the live database.
const liveTarget = process.env.STUDIO_API_TARGET;

export default defineConfig({
  // Deployed under https://sffwiki.org/build-studio/ with VITE_BASE=/build-studio/
  base: process.env.VITE_BASE ?? '/',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5178,
    proxy: {
      '/api/studio': liveTarget
        ? {
            target: liveTarget,
            changeOrigin: true,
            secure: true,
            rewrite: (path) => `/build-studio${path}`,
            bypass: (req, res) => {
              if (req.method !== 'GET' && req.method !== 'HEAD' && res) {
                res.statusCode = 405;
                res.setHeader('content-type', 'application/json');
                res.end(JSON.stringify({ detail: 'Read-only: live API proxy blocks writes in dev' }));
                return false;
              }
            },
          }
        : {
            target: 'http://127.0.0.1:8078',
            changeOrigin: true,
          },
    },
  },
});
