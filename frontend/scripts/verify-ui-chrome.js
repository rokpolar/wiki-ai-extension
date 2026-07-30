import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const app = readFileSync(resolve(root, "src/App.svelte"), "utf8");
const themeToggle = readFileSync(resolve(root, "src/ThemeToggleButton.svelte"), "utf8");
const theme = readFileSync(resolve(root, "src/theme.js"), "utf8");

const requiredInApp = [
  "wikiHome",
  "floating-actions",
  "wiki-back-btn",
  "ThemeToggleButton",
  "toggleTheme",
  "sffwiki로 돌아가기"
];

const requiredInThemeToggle = ["theme-toggle"];

const requiredInTheme = ["applyTheme", "toggleTheme", "syncThemeToWiki", "initThemeEarly"];

const missing = [
  ...requiredInApp.filter((s) => !app.includes(s)),
  ...requiredInThemeToggle.filter((s) => !themeToggle.includes(s)),
  ...requiredInTheme.filter((s) => !theme.includes(s))
];

if (missing.length) {
  console.error("[verify-ui-chrome] Missing required UI chrome:", missing.join(", "));
  process.exit(1);
}

console.log("[verify-ui-chrome] OK — wiki back link and theme toggle present");
