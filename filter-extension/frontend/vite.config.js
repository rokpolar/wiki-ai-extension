// Vite 빌드 설정: React UI를 backend/static/filter-ui로 출력한다
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "/filter-extension/static/filter-ui/",
  plugins: [react()],
  build: {
    outDir: "../backend/static/filter-ui",
    emptyOutDir: true,
    assetsDir: "assets"
  },
  test: { environment: "node", include: ["src/**/*.test.js"] }
});
