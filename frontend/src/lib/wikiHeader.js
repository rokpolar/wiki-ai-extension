/**
 * 위키 Vector 헤더 — 위키 대문과 같은 상단 바(로고·검색·사용자 메뉴)를 가져와 붙인다.
 *
 * 스킨 CSS가 준비된 뒤에만 HTML을 넣어, 스타일 없는 드롭다운이 잠깐 펼쳐져 보이지 않게 한다.
 * Vector CSS에는 페이지 전체 레이아웃 규칙도 들어 있으므로 앱 레이아웃을 지키는 시트를 덧붙인다.
 */

import { api } from "./api.js";

const STYLE_LINK_ID = "wiki-vector-header-styles";
const SHIELD_STYLE_ID = "wiki-vector-app-shield";
const APP_SHIELD_CSS = `
.app-shell {
  display: grid !important;
  grid-template-columns: var(--rail-width, 12.5rem) minmax(0, 1fr) !important;
}
.wiki-rail { display: flex !important; visibility: visible !important; opacity: 1 !important; }
.wiki-rail .side-nav { display: grid !important; visibility: visible !important; opacity: 1 !important; }
@media (max-width: 860px) and (orientation: portrait) {
  .app-shell { display: block !important; grid-template-columns: none !important; }
  .wiki-rail .side-nav { display: none !important; }
}`;

let payloadPromise = null;

function installAppShield() {
  if (document.getElementById(SHIELD_STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = SHIELD_STYLE_ID;
  style.textContent = APP_SHIELD_CSS;
  document.head.appendChild(style);
}

function loadStylesheet(href) {
  return new Promise((resolve) => {
    let link = document.getElementById(STYLE_LINK_ID);
    if (!link) {
      link = document.createElement("link");
      link.id = STYLE_LINK_ID;
      link.rel = "stylesheet";
      link.href = href;
      document.head.appendChild(link);
    } else if (link.sheet) {
      resolve();
      return;
    }
    link.addEventListener("load", () => resolve(), { once: true });
    link.addEventListener("error", () => resolve(), { once: true });
  });
}

/** 헤더 HTML과 스타일을 한 번만 불러온다 (main.js에서 앱 마운트 전에 시작한다). */
export function loadWikiHeader() {
  payloadPromise ??= api
    .get("/wiki-chrome/header", { allow401: true })
    .catch(() => ({ html: "", style_href: "", wiki_origin: "" }))
    .then(async (payload) => {
      if (payload.html && payload.style_href) await loadStylesheet(payload.style_href);
      installAppShield();
      return payload;
    });
  return payloadPromise;
}

/** 헤더 안의 상대 링크·검색 폼이 AI Extension이 아닌 위키로 가도록 절대 주소로 바꾼다. */
export function absolutizeWikiLinks(root, wikiOrigin) {
  const origin = (wikiOrigin || window.location.origin).replace(/\/$/, "");
  const absolute = (value) => (/^https?:\/\//i.test(value) ? value : `${origin}${value.startsWith("/") ? "" : "/"}${value}`);

  for (const node of root.querySelectorAll("[href]")) {
    const href = node.getAttribute("href") || "";
    if (/^\s*javascript:/i.test(href)) node.removeAttribute("href");
    else if (href && !href.startsWith("#")) node.setAttribute("href", absolute(href));
  }
  for (const form of root.querySelectorAll("form[action]")) {
    const action = form.getAttribute("action");
    if (action) form.setAttribute("action", absolute(action));
  }
}
