/**
 * UI 크롬(위키 복귀 링크·테마 토글) 회귀 방지 검사.
 *
 * 화면 조각이 여러 컴포넌트로 나뉘어 있어도 빠지지 않았는지 보기 위해
 * src 아래 모든 .svelte/.js를 한 덩어리로 합쳐 검사한다.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

const srcDir = resolve(import.meta.dirname, "../src");

// src 아래 모든 소스 파일 경로를 모읍니다
function collectSourceFiles(dir) {
  const files = [];
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) {
      files.push(...collectSourceFiles(path));
    } else if (entry.endsWith(".svelte") || entry.endsWith(".js")) {
      files.push(path);
    }
  }
  return files;
}

const sourceFiles = collectSourceFiles(srcDir);
const allSource = sourceFiles.map((path) => readFileSync(path, "utf8")).join("\n");

// UI 어딘가에는 반드시 남아 있어야 하는 조각들
const REQUIRED_SNIPPETS = [
  "wikiHome",
  "floating-actions",
  "wiki-back-btn",
  "ThemeToggleButton",
  "theme-toggle",
  "toggleTheme",
  "sffwiki로 돌아가기",
  "applyTheme",
  "syncThemeToWiki",
  "initThemeEarly"
];

const missing = REQUIRED_SNIPPETS.filter((snippet) => !allSource.includes(snippet));

if (missing.length) {
  console.error("[verify-ui-chrome] Missing required UI chrome:", missing.join(", "));
  process.exit(1);
}

console.log(
  `[verify-ui-chrome] OK — ${sourceFiles.length} source files, wiki back link and theme toggle present`
);
