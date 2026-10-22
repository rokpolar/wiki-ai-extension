import { initThemeEarly } from "./theme.js";
import { initLocale } from "./i18n.svelte.js";

initThemeEarly();
initLocale();

import App from "./App.svelte";
import "./styles.css";
import { mount } from "svelte";

const app = mount(App, {
  target: document.getElementById("app")
});

export default app;
