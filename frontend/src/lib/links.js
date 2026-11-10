/** 화면 곳곳에서 쓰는 고정 링크. */

import { appUrl } from "./api.js";

const wikiOrigin = globalThis.WIKI_PUBLIC_URL;
export const WIKI_HOME = `${wikiOrigin?.startsWith("http") ? new URL(wikiOrigin).origin : window.location.origin}/`;
export const LOGO_URL = appUrl("/static/logo-icon.png");
