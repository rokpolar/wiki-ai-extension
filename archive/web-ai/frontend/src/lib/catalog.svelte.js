/** 화면 공용 데이터 — 틀 목록과 입력 제한값 (로그인 후 한 번 불러온다). */

import { api } from "./api.js";
import { isBlockedTemplateName } from "./templates.js";

export const catalog = $state({
  /** @type {Array<{name: string, description: string, required: string[], optional: string[], source: string, has_template_data: boolean}>} */
  templates: [],
  templatesLoaded: false,
  maxText: 8000,
  maxAppendText: 4000,
  maxImages: 4
});

let loading = null;

export function loadCatalog() {
  loading ??= Promise.allSettled([
    api.get("/templates").then((items) => {
      catalog.templates = items.filter((item) => !isBlockedTemplateName(item.name));
    }),
    api.get("/limits").then((limits) => {
      catalog.maxText = limits.max_text_length || catalog.maxText;
      catalog.maxAppendText = limits.max_append_text_length || catalog.maxAppendText;
      catalog.maxImages = limits.max_images || catalog.maxImages;
    })
  ]).finally(() => {
    catalog.templatesLoaded = true;
  });
  return loading;
}
