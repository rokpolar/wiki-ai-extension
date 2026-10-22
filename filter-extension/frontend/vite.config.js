// Vite 빌드 설정: Svelte UI를 backend/static/filter-ui로 출력한다
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

export default defineConfig({
  base: "/filter-extension/static/filter-ui/",
  plugins: [svelte()],
  build: {
    outDir: "../backend/static/filter-ui",
    emptyOutDir: true,
    assetsDir: "assets"
  },
  test: { environment: "node", include: ["src/**/*.test.js"] }
});
