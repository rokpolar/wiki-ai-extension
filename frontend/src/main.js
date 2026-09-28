import "./styles.css";

import { mount } from "svelte";

import App from "./App.svelte";

// 테마는 index.html의 인라인 스크립트가 첫 페인트 전에 적용한다
mount(App, { target: document.getElementById("app") });
