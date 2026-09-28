// Vite 빌드 설정 — Svelte UI를 backend/static/ui로 출력한다 (빌드 결과는 git에 커밋한다)
//
// base를 상대 경로("./")로 두면 청크·폰트가 서로를 상대 경로로 참조하므로
// 서버의 공개 경로 접두사(AI_EXTENSION_BASE_PATH)와 상관없이 동작한다.
// index.html의 에셋 경로만 scripts/postbuild.js가 서버 placeholder로 바꾼다.
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  plugins: [svelte()],
  build: {
    outDir: "../backend/static/ui",
    emptyOutDir: true,
    assetsDir: "assets",
    target: "es2022",
    // 작은 폰트·아이콘도 파일로 두어 브라우저가 오래 캐시하게 한다
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false }
  },
  server: {
    // 개발 서버: API·정적 파일은 로컬 백엔드(uvicorn :8000)로 넘긴다
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/static": "http://127.0.0.1:8000"
    }
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.js"]
  }
});
