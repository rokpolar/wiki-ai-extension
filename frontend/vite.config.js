// Vite 빌드 설정: Svelte UI를 ai_extension_build로 출력한다
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

export default defineConfig({
  base: "/ai-extension/static/ai-extension-ui/",
  plugins: [svelte()],
  build: {
    outDir: "../ai_extension_build",
    emptyOutDir: true,
    assetsDir: "assets"
  }
});
