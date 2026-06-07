import { copyFileSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const outDir = resolve(import.meta.dirname, "../../ai_extension_build");
const indexPath = resolve(outDir, "index.html");
const pages = ["test_index.html", "dcimport.html", "append.html", "login.html"];
const basePlaceholder = "{{AI_EXTENSION_BASE}}";

// index.html의 베이스 경로 placeholder 토큰을 하나로 통일한다
function normalizeBasePlaceholder(html) {
  let result = html;
  for (const token of ["/__AI_EXTENSION_BASE__", "__AI_EXTENSION_BASE__", "/__WIKI_AI_EXTENSION_BASE__", "__WIKI_AI_EXTENSION_BASE__"]) {
    result = result.replaceAll(token, basePlaceholder);
  }
  return result;
}

// index.html을 각 UI HTML 페이지 파일로 복사한다
function copyHtmlPages() {
  for (const page of pages) {
    copyFileSync(indexPath, resolve(outDir, page));
  }
}

const html = normalizeBasePlaceholder(readFileSync(indexPath, "utf8"));
writeFileSync(indexPath, html);
copyHtmlPages();
