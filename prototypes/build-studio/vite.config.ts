import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Optional: point the dev server at the deployed API (read-only), e.g.
//   STUDIO_API_TARGET=https://sffwiki.org npm run dev
// Production serves the API under /build-studio/api/studio. Non-GET requests are
// rejected locally so a dev session can never write to the live database.
const liveTarget = process.env.STUDIO_API_TARGET;

export default defineConfig(({ command, isPreview }) => ({
  // Deployed under https://sffwiki.org/build-studio/. Default builds (and `vite preview`)
  // to /build-studio/ so `npm run build` cannot accidentally emit root /assets/ paths;
  // `vite dev` keeps / and VITE_BASE still overrides any mode.
  base: process.env.VITE_BASE ?? (command === 'build' || isPreview ? '/build-studio/' : '/'),
  plugins: [react()],
  build: {
    // vendor-three-core (three/build, minified) is ~565 kB and cannot be split
    // further; every app chunk stays well under 500 kB. Raise just enough to
    // cover three core so new oversized app chunks still warn.
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        // Split large vendors into stable chunks for long-term caching.
        // Pathtracer stays in its own chunk that is only reached via the lazy
        // pathtracerSnapshot import, so it never lands in the entry chunk.
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('/node_modules/three-gpu-pathtracer/') || id.includes('/node_modules/three-mesh-bvh/')) {
            return 'vendor-pathtracer';
          }
          if (id.includes('/node_modules/three/examples/')) return 'vendor-three-addons';
          if (id.includes('/node_modules/three/')) return 'vendor-three-core';
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return 'vendor-react';
          return undefined;
        },
      },
    },
  },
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
}));
