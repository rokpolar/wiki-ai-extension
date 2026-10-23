/**
 * filter-extension UI 다국어(i18n).
 *
 * 접속 위치 기반 자동 선택:
 *   1) URL ?lang=  (명시 선택)
 *   2) localStorage 저장값 (명시 선택)
 *   3) 접속 위치 추정: 브라우저 IANA 타임존 -> 언어, 실패 시 navigator.language
 *   4) 기본값 영어(en)
 *
 * theme.js와 동일하게 라이브러리 없이 동작하며, Svelte 5 runes로 전역 반응형 상태를 노출한다.
 */
export const LOCALE_STORAGE_KEY = "filter-extension-locale";
export const SUPPORTED = ["ko", "en", "ja", "zh"];
export const LOCALE_NAMES = { ko: "한국어", en: "English", ja: "日本語", zh: "中文" };

const DICT = {
  ko: {
    noProducts: "등록된 공개 제품 문서가 없습니다. 테스트 문서는 제품 목록에서 제외합니다.",
    loading: "제품 사양을 불러오는 중…",
    browse: "분류 탐색",
    wikiHome: "위키 대문",
    products: "제품 목록",
    minimum: "최솟값",
    maximum: "최댓값",
    unknown: "미확인",
    sourceDetails: "원문 설명",
    caseFilterNote: "치수는 같은 구성 안에서 모두 일치해야 합니다. 배플 등 적용 조건을 확인하세요. 미확인 치수는 숫자 검색에서 제외합니다.",

    memoryFilterNote: "속도는 MT/s 단위로 개별 값을 선택합니다. 용량·속도·타이밍을 함께 고르면 같은 SKU에 모두 맞는 제품만 표시합니다. SKU 조합이 없는 다중 사양 제품은 조합 검색에서 제외됩니다.",
    skuCount: "SKU {count}개 · 조합 확인 가능",
    appTitle: "부품 비교",
    language: "언어",
    themeDark: "다크",
    themeLight: "라이트",
    filter: "필터",
    reset: "초기화",
    closeFilters: "필터 닫기",
    noFacets: "이 부품군에는 필터가 없습니다.",
    group: "부품군",
    searchPlaceholder: "제품 이름 검색...",
    sort: "정렬",
    byName: "이름순",
    noResults: "조건에 맞는 제품이 없습니다.",
    loadGroupError: "부품군 데이터를 불러오지 못했습니다.",
    loadListError: "부품군 목록을 불러오지 못했습니다.",
    itemsSuffix: "개",
    noImage: "이미지 없음",
    compareAdd: "+ 비교",
    compareAdded: "✓ 비교중",
    compareAddTitle: "비교 담기",
    compareRemoveTitle: "비교 취소",
    compareBarLabel: "비교 담은 제품",
    remove: "제외",
    removeAria: "{name} 비교에서 제외",
    addProduct: "제품 추가",
    clearAll: "전체 취소",
    doCompare: "비교하기",
    compareTitle: "제품 비교",
    backToList: "← 목록으로",
    model: "모델",
    addMoreHint: "목록에서 제품을 더 담아보세요",
    noSpec: "비교할 스펙 정보가 없습니다.",
  },
  en: {
    noProducts: "No public product articles yet. Test pages are excluded.",
    loading: "Loading product specifications…",
    browse: "Browse categories",
    wikiHome: "Wiki home",
    products: "Products",
    minimum: "minimum",
    maximum: "maximum",
    unknown: "Unconfirmed",
    sourceDetails: "Source details",
    caseFilterNote: "Dimensions must match the same configuration. Check conditions such as the GPU baffle. Unconfirmed dimensions are excluded from numeric searches.",

    memoryFilterNote: "Select an exact transfer rate in MT/s. Capacity, speed and timings must match the same SKU. Multi-spec products without SKU combinations are excluded from combined searches.",
    skuCount: "{count} SKUs · combinations available",
    appTitle: "Part Comparison",
    language: "Language",
    themeDark: "Dark",
    themeLight: "Light",
    filter: "Filters",
    reset: "Reset",
    closeFilters: "Close filters",
    noFacets: "No filters for this category.",
    group: "Category",
    searchPlaceholder: "Search products...",
    sort: "Sort",
    byName: "By name",
    noResults: "No products match your filters.",
    loadGroupError: "Failed to load category data.",
    loadListError: "Failed to load category list.",
    itemsSuffix: "",
    noImage: "No image",
    compareAdd: "+ Compare",
    compareAdded: "✓ Added",
    compareAddTitle: "Add to comparison",
    compareRemoveTitle: "Remove from comparison",
    compareBarLabel: "Products to compare",
    remove: "Remove",
    removeAria: "Remove {name} from comparison",
    addProduct: "Add product",
    clearAll: "Clear all",
    doCompare: "Compare",
    compareTitle: "Product Comparison",
    backToList: "← Back to list",
    model: "Model",
    addMoreHint: "Add more products from the list",
    noSpec: "No spec data to compare.",
  },
  ja: {
    noProducts: "公開製品の記事はまだありません。テスト記事は対象外です。",
    loading: "製品仕様を読み込み中…",
    browse: "カテゴリ一覧",
    wikiHome: "ホーム",
    products: "製品一覧",
    minimum: "最小値",
    maximum: "最大値",
    unknown: "未確認",
    sourceDetails: "原文の説明",
    caseFilterNote: "寸法は同じ構成内で一致する必要があります。バッフル等の条件を確認してください。未確認の寸法は数値検索の対象外です。",

    memoryFilterNote: "速度はMT/s単位で選択します。容量・速度・タイミングは同じSKUに一致する製品のみ表示します。SKU情報のない複数仕様の製品は組み合わせ検索から除外します。",
    skuCount: "{count} SKU · 組み合わせ確認可能",
    appTitle: "パーツ比較",
    language: "言語",
    themeDark: "ダーク",
    themeLight: "ライト",
    filter: "フィルター",
    reset: "リセット",
    closeFilters: "フィルターを閉じる",
    noFacets: "このカテゴリにはフィルターがありません。",
    group: "カテゴリ",
    searchPlaceholder: "製品名を検索...",
    sort: "並び替え",
    byName: "名前順",
    noResults: "条件に一致する製品がありません。",
    loadGroupError: "カテゴリデータの読み込みに失敗しました。",
    loadListError: "カテゴリ一覧の読み込みに失敗しました。",
    itemsSuffix: "件",
    noImage: "画像なし",
    compareAdd: "+ 比較",
    compareAdded: "✓ 比較中",
    compareAddTitle: "比較に追加",
    compareRemoveTitle: "比較から外す",
    compareBarLabel: "比較する製品",
    remove: "外す",
    removeAria: "{name} を比較から外す",
    addProduct: "製品を追加",
    clearAll: "すべて解除",
    doCompare: "比較する",
    compareTitle: "製品比較",
    backToList: "← 一覧へ戻る",
    model: "モデル",
    addMoreHint: "一覧から製品を追加してください",
    noSpec: "比較できるスペック情報がありません。",
  },
  zh: {
    noProducts: "暂无公开产品条目。测试页面不在产品列表中。",
    loading: "正在加载产品规格…",
    browse: "浏览分类",
    wikiHome: "首页",
    products: "产品列表",
    minimum: "最小值",
    maximum: "最大值",
    unknown: "未确认",
    sourceDetails: "原文说明",
    caseFilterNote: "尺寸必须同时匹配同一配置。请确认挡板等条件。未确认尺寸不参与数值筛选。",

    memoryFilterNote: "按MT/s选择具体速率。容量、速率和时序必须匹配同一SKU。没有SKU组合信息的多规格产品不参与组合筛选。",
    skuCount: "{count} 个SKU · 可验证组合",
    appTitle: "配件对比",
    language: "语言",
    themeDark: "深色",
    themeLight: "浅色",
    filter: "筛选",
    reset: "重置",
    closeFilters: "关闭筛选",
    noFacets: "该分类没有可用筛选。",
    group: "分类",
    searchPlaceholder: "搜索产品...",
    sort: "排序",
    byName: "按名称",
    noResults: "没有符合条件的产品。",
    loadGroupError: "加载分类数据失败。",
    loadListError: "加载分类列表失败。",
    itemsSuffix: "个",
    noImage: "无图片",
    compareAdd: "+ 对比",
    compareAdded: "✓ 已加入",
    compareAddTitle: "加入对比",
    compareRemoveTitle: "取消对比",
    compareBarLabel: "待对比产品",
    remove: "移除",
    removeAria: "从对比中移除 {name}",
    addProduct: "添加产品",
    clearAll: "全部清除",
    doCompare: "开始对比",
    compareTitle: "产品对比",
    backToList: "← 返回列表",
    model: "型号",
    addMoreHint: "从列表中添加更多产品",
    noSpec: "没有可对比的规格信息。",
  },
};

// 타임존(접속 위치) -> 언어. 주요 도시만 매핑하고 나머지는 영어로 폴백.
const TZ_LOCALE = [
  [/Seoul|Pyongyang/i, "ko"],
  [/Tokyo|Osaka/i, "ja"],
  [/Shanghai|Chongqing|Urumqi|Harbin|Hong_Kong|Macau|Macao|Taipei|Chungking/i, "zh"],
];

function normalizeLang(code) {
  const c = (code || "").toLowerCase();
  if (c.startsWith("ko")) return "ko";
  if (c.startsWith("ja")) return "ja";
  if (c.startsWith("zh") || c.startsWith("yue")) return "zh";
  if (c.startsWith("en")) return "en";
  return null;
}

/** 접속 위치(타임존) 우선, 실패 시 브라우저 언어로 추정. */
export function detectLocale() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    for (const [re, loc] of TZ_LOCALE) if (re.test(tz)) return loc;
  } catch (_) {}
  const langs = navigator.languages && navigator.languages.length
    ? navigator.languages
    : [navigator.language];
  for (const l of langs) {
    const norm = normalizeLang(l);
    if (norm) return norm;
  }
  return "en";
}

let _explicit = false;

function resolveInitialLocale() {
  try {
    const url = new URLSearchParams(location.search).get("lang");
    if (SUPPORTED.includes(url)) {
      _explicit = true;
      return url;
    }
  } catch (_) {}
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY);
    if (SUPPORTED.includes(saved)) {
      _explicit = true;
      return saved;
    }
  } catch (_) {}
  return detectLocale();
}

// 전역 반응형 상태(여러 모듈/컴포넌트가 공유).
export const i18n = $state({ locale: resolveInitialLocale() });

/** 사용자가 명시적으로 언어를 골랐는지(=URL에 반영할지). */
export function localeExplicit() {
  return _explicit;
}

function applyHtmlLang() {
  try {
    document.documentElement.lang = i18n.locale;
    document.title = `${t("appTitle")} · sffwiki`;
  } catch (_) {}
}

/** main.js에서 가능한 한 일찍 호출(html lang/title 적용). */
export function initLocale() {
  applyHtmlLang();
}

export function setLocale(loc) {
  if (!SUPPORTED.includes(loc)) return;
  i18n.locale = loc;
  _explicit = true;
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, loc);
  } catch (_) {}
  applyHtmlLang();
}

/** 번역 조회. vars로 `{name}` 같은 placeholder 치환. */
export function t(key, vars) {
  const table = DICT[i18n.locale] || DICT.en;
  let s = table[key] ?? DICT.en[key] ?? key;
  if (vars) {
    for (const k in vars) s = s.split(`{${k}}`).join(vars[k]);
  }
  return s;
}
