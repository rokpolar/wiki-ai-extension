// 빌드 후처리
// 1) index.html의 상대 에셋 경로를 서버가 채우는 베이스 경로 placeholder로 바꾼다.
//    index.html은 /ai-extension/append 처럼 여러 경로에서 같은 파일로 제공되므로
//    "./assets/..." 상대 경로로는 에셋을 찾을 수 없다.
// 2) 본문 폰트를 preload해 첫 렌더에서 글꼴이 바뀌는 시간을 줄인다.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const outDir = resolve(import.meta.dirname, "../../backend/static/ui");
const indexPath = resolve(outDir, "index.html");
const ASSET_PREFIX = "{{AI_EXTENSION_BASE}}/static/ui/assets/";

let html = readFileSync(indexPath, "utf8").replaceAll(/(["'])\.\/assets\//g, `$1${ASSET_PREFIX}`);

const font = readdirSync(resolve(outDir, "assets")).find((name) => name.endsWith(".woff2"));
if (font) {
  const preload = `<link rel="preload" href="${ASSET_PREFIX}${font}" as="font" type="font/woff2" crossorigin>`;
  html = html.replace("</head>", `  ${preload}\n  </head>`);
}

if (html.includes('"./assets/') || !html.includes(ASSET_PREFIX)) {
  console.error("[postbuild] index.html의 에셋 경로를 바꾸지 못했습니다.");
  process.exit(1);
}

writeFileSync(indexPath, html);
console.log("[postbuild] index.html 에셋 경로를 서버 베이스 경로 placeholder로 바꿨습니다.");
