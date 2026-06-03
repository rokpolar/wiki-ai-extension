import { initThemeEarly } from "./theme.js";

initThemeEarly();

// Svelte 앱을 DOM #app 요소에 마운트한다
import App from "./App.svelte";
import "./styles.css";
import { mount } from "svelte";

const app = mount(App, {
  target: document.getElementById("app")
});

export default app;
