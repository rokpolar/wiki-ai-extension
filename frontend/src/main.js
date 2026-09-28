import "./styles.css";

import { mount } from "svelte";

import App from "./App.svelte";
import { loadWikiHeader } from "./lib/wikiHeader.js";
import { applyTheme } from "./theme.js";

// 위키 헤더는 앱 마운트와 동시에 받기 시작한다 (첫 화면에 바로 보이도록)
loadWikiHeader();

// 다른 탭에서 위키 테마를 바꾸고 돌아오면 반영한다
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") applyTheme();
});

mount(App, { target: document.getElementById("app") });
