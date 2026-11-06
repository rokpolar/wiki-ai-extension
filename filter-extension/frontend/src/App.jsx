import { useEffect, useMemo, useState } from "react";
import { createLatestRequest } from "./lib/latestRequest.js";
import { fetchGroup, fetchTemplates } from "./api.js";
import { toggleTheme } from "./theme.js";
import { LOCALE_NAMES, SUPPORTED, i18n, localeExplicit, setLocale, t, useLocale } from "./i18n.js";
import { matchesFilters } from "./lib/filtering.js";
import CompareBar from "./lib/CompareBar.jsx";
import CompareView from "./lib/CompareView.jsx";
import FacetSidebar from "./lib/FacetSidebar.jsx";
import GroupSelector from "./lib/GroupSelector.jsx";
import ProductCard from "./lib/ProductCard.jsx";
import ThemeToggleButton from "./ThemeToggleButton.jsx";

const COMPARE_MAX = 4;
const WIKI_HOME = "https://sffwiki.org/";

function readUrl() {
  const params = new URLSearchParams(location.search);
  const tagFilters = {};
  const rangeFilters = {};
  try {
    for (const [key, value] of Object.entries(JSON.parse(params.get("f") || "{}"))) {
      if (key.startsWith("t:")) tagFilters[key.slice(2)] = value;
      else if (key.startsWith("r:")) rangeFilters[key.slice(2)] = value;
    }
  } catch {
    // 잘못된 주소의 필터는 무시한다.
  }
  return {
    group: params.get("g") || "",
    search: params.get("q") || "",
    sortKey: params.get("s") || "",
    currency: params.get("c") || "",
    tagFilters,
    rangeFilters,
  };
}

function hasRange(range) {
  return range && (range.min != null || range.max != null);
}

export default function App() {
  const locale = useLocale();
  const [initialUrl] = useState(readUrl);
  const [groupRequest] = useState(createLatestRequest);

  const [groups, setGroups] = useState([]);
  const [current, setCurrent] = useState("");
  const [group, setGroup] = useState(null);
  const [loadingGroups, setLoadingGroups] = useState(true);
  const [loadingGroup, setLoadingGroup] = useState(false);
  const [error, setError] = useState("");
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "light");

  const [search, setSearch] = useState(initialUrl.search);
  const [tagFilters, setTagFilters] = useState(initialUrl.tagFilters); // {field: [values]}
  const [rangeFilters, setRangeFilters] = useState(initialUrl.rangeFilters); // {field: {min,max}}
  const [currency, setCurrency] = useState(initialUrl.currency);
  const [sortKey, setSortKey] = useState(initialUrl.sortKey); // "" = 이름순
  const [showFilters, setShowFilters] = useState(false); // 필터 패널 토글(기본 닫힘 → 부품군만 먼저 선택)

  const [compareSet, setCompareSet] = useState([]); // 비교 담은 제품(item) 목록, 최대 COMPARE_MAX
  const [showCompare, setShowCompare] = useState(false); // 비교 뷰 활성화 여부

  const facets = useMemo(() => group?.facets || [], [group]);
  const visibleFacets = facets.filter((facet) => !facet.currency || facet.currency === currency);
  const skuFields = group?.sku_fields;
  const configurationFields = group?.configuration_fields;

  // 범위 패싯 메타(스펙바/정렬 단위·범위용)
  const ranges = useMemo(
    () =>
      Object.fromEntries(
        facets
          .filter((facet) => facet.widget === "range" || facet.widget === "dimensions")
          .map((facet) => [facet.field, { min: facet.min, max: facet.max, unit: facet.unit }]),
      ),
    [facets],
  );

  const sortOptions = visibleFacets
    .filter(
      (facet) =>
        (facet.widget === "range" || facet.widget === "dimensions") &&
        !(configurationFields || []).includes(facet.field),
    )
    .map((facet) => ({ key: facet.field, label: facet.label }));

  const activeFilterCount =
    (search.trim() ? 1 : 0) +
    Object.values(tagFilters).filter((value) => value && value.length).length +
    Object.values(rangeFilters).filter(hasRange).length;

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    const matched = (group?.items || []).filter((item) => {
      if (query) {
        const haystack = `${item.title} ${Object.values(item.display || {}).join(" ")}`.toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return matchesFilters(item, tagFilters, rangeFilters, skuFields || [], configurationFields || []);
    });

    if (!sortKey) return matched.sort((a, b) => a.title.localeCompare(b.title, locale));
    return matched.sort((a, b) => {
      const left = a.num?.[sortKey];
      const right = b.num?.[sortKey];
      if (left == null && right == null) return 0;
      if (left == null) return 1;
      if (right == null) return -1;
      return right - left; // 큰 값 우선
    });
  }, [group, search, tagFilters, rangeFilters, skuFields, configurationFields, sortKey, locale]);

  // --- URL 동기화 ----------------------------------------------------------
  useEffect(() => {
    if (!current) return;
    const params = new URLSearchParams();
    params.set("g", current);
    if (currency) params.set("c", currency);
    if (search.trim()) params.set("q", search.trim());
    const filters = {};
    for (const [key, value] of Object.entries(tagFilters)) if (value && value.length) filters[`t:${key}`] = value;
    for (const [key, value] of Object.entries(rangeFilters)) if (hasRange(value)) filters[`r:${key}`] = value;
    if (Object.keys(filters).length) params.set("f", JSON.stringify(filters));
    if (sortKey) params.set("s", sortKey);
    if (localeExplicit()) params.set("lang", locale);
    history.replaceState(null, "", `?${params}`);
  }, [current, currency, search, tagFilters, rangeFilters, sortKey, locale]);

  // --- 데이터 로드 ---------------------------------------------------------
  async function selectGroup(name, { keepFilters = false } = {}) {
    if (!keepFilters) {
      setSearch("");
      setTagFilters({});
      setRangeFilters({});
      setSortKey("");
      setCurrency("");
    }
    setCompareSet([]);
    setShowCompare(false);
    setCurrent(name);
    setGroup(null);
    setError("");
    setLoadingGroup(true);
    await groupRequest.run((signal) => fetchGroup(name, { signal }), {
      success: (data) => {
        if (data?.template !== name) {
          setError(t("loadGroupError"));
          return;
        }
        setGroup(data);
        setCurrency((value) => ((data.price_currencies || []).includes(value) ? value : data.default_currency || ""));
        setSortKey((value) => value || data.card?.sort_default || "");
      },
      error: (cause) => setError(cause.message || t("loadGroupError")),
      finish: () => setLoadingGroup(false),
    });
  }

  useEffect(() => {
    let disposed = false;
    fetchTemplates().then(
      (data) => {
        if (disposed) return;
        const list = data.groups || [];
        setGroups(list);
        setLoadingGroups(false);
        const start = list.find((item) => item.name === initialUrl.group)?.name || list[0]?.name;
        if (start) selectGroup(start, { keepFilters: Boolean(initialUrl.group) });
      },
      (cause) => {
        if (disposed) return;
        setError(cause.message || t("loadListError"));
        setLoadingGroups(false);
      },
    );
    return () => {
      disposed = true;
      groupRequest.cancel();
    };
    // 첫 화면에서 한 번만 불러온다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- 필터 조작 -----------------------------------------------------------
  function changeCurrency(value) {
    const moneyFields = new Set(facets.filter((facet) => facet.currency).map((facet) => facet.field));
    setCurrency(value);
    setRangeFilters((filters) =>
      Object.fromEntries(Object.entries(filters).filter(([field]) => !moneyFields.has(field))),
    );
    if (moneyFields.has(sortKey)) setSortKey("");
  }

  function toggleTag(field, value) {
    setTagFilters((filters) => {
      const selected = filters[field] || [];
      const next = selected.includes(value) ? selected.filter((item) => item !== value) : [...selected, value];
      return { ...filters, [field]: next };
    });
  }

  function resetFilters() {
    setSearch("");
    setTagFilters({});
    setRangeFilters({});
  }

  // --- 비교 담기 ----------------------------------------------------------
  const isCompared = (item) => compareSet.some((entry) => entry.title === item.title);

  function toggleCompare(item) {
    if (isCompared(item)) setCompareSet(compareSet.filter((entry) => entry.title !== item.title));
    else if (compareSet.length < COMPARE_MAX) setCompareSet([...compareSet, item]);
  }

  function removeCompare(title) {
    const next = compareSet.filter((entry) => entry.title !== title);
    setCompareSet(next);
    if (next.length < 2) setShowCompare(false);
  }

  function clearCompare() {
    setCompareSet([]);
    setShowCompare(false);
  }

  const compareBarVisible = compareSet.length > 0 && !showCompare;

  return (
    <div className={`app ${compareBarVisible ? "has-compare-bar" : ""}`}>
      <header className="topbar">
        <h1>
          <a className="brand" href={WIKI_HOME}>
            sffwiki
          </a>
        </h1>
        <div className="spacer"></div>
        <select
          className="lang-select"
          aria-label={t("language")}
          value={i18n.locale}
          onChange={(event) => setLocale(event.target.value)}
        >
          {SUPPORTED.map((code) => (
            <option key={code} value={code}>
              {LOCALE_NAMES[code]}
            </option>
          ))}
        </select>
        <ThemeToggleButton theme={theme} onClick={() => setTheme(toggleTheme(theme))} />
      </header>

      {loadingGroups ? (
        <div className="spinner"></div>
      ) : error && !groups.length ? (
        <p className="notice error">{error}</p>
      ) : (
        <>
          <GroupSelector groups={groups} current={current} onSelect={(name) => selectGroup(name)} />

          {group?.sku_fields?.length ? <p className="notice">{t("memoryFilterNote")}</p> : null}
          {group?.stale ? (
            <p className="notice" role="status">
              {t("staleData")}
            </p>
          ) : null}

          <div className={`layout ${showFilters ? "show-filters" : ""}`} style={{ marginTop: 14 }}>
            {showFilters ? (
              <FacetSidebar
                facets={visibleFacets}
                currencies={group?.price_currencies || []}
                currency={currency}
                onCurrency={changeCurrency}
                search={search}
                tagFilters={tagFilters}
                rangeFilters={rangeFilters}
                hasActiveFilters={activeFilterCount > 0}
                onSearch={setSearch}
                onToggleTag={toggleTag}
                onRange={(field, value) => setRangeFilters((filters) => ({ ...filters, [field]: value }))}
                onReset={resetFilters}
                onClose={() => setShowFilters(false)}
              />
            ) : null}

            <section>
              <div className="results-head">
                {facets.length > 0 ? (
                  <button
                    className={`btn-filter ${showFilters ? "active" : ""}`}
                    onClick={() => setShowFilters(!showFilters)}
                  >
                    <span className="ic">☰</span> {t("filter")}
                    {activeFilterCount ? ` · ${activeFilterCount}` : ""}
                  </button>
                ) : null}
                <span className="count">
                  {filtered.length} / {group?.total ?? 0}
                  {t("itemsSuffix")}
                </span>
                <div className="spacer"></div>
                {sortOptions.length ? (
                  <label className="sort">
                    {t("sort")}:{" "}
                    <select value={sortKey} onChange={(event) => setSortKey(event.target.value)}>
                      <option value="">{t("byName")}</option>
                      {sortOptions.map((option) => (
                        <option key={option.key} value={option.key}>
                          {option.label} ↓
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
              </div>

              {loadingGroup ? (
                <div className="spinner"></div>
              ) : error ? (
                <p className="notice error">{error}</p>
              ) : filtered.length === 0 ? (
                <p className="notice">{t("noResults")}</p>
              ) : (
                <div className={`grid ${group?.sku_fields?.length ? "memory-grid" : ""}`}>
                  {filtered.map((item) => (
                    <ProductCard
                      key={item.title}
                      item={item}
                      card={group?.card}
                      ranges={ranges}
                      selected={isCompared(item)}
                      disabled={compareSet.length >= COMPARE_MAX && !isCompared(item)}
                      onToggleCompare={toggleCompare}
                    />
                  ))}
                </div>
              )}
            </section>
          </div>

          {showFilters ? (
            <div
              className="backdrop"
              onClick={() => setShowFilters(false)}
              onKeyDown={(event) => event.key === "Escape" && setShowFilters(false)}
              role="button"
              tabIndex={-1}
              aria-label={t("closeFilters")}
            ></div>
          ) : null}

          {compareBarVisible ? (
            <CompareBar
              items={compareSet}
              max={COMPARE_MAX}
              onRemove={removeCompare}
              onClear={clearCompare}
              onCompare={() => compareSet.length >= 2 && setShowCompare(true)}
            />
          ) : null}

          {showCompare ? (
            <CompareView
              items={compareSet}
              fields={group?.spec_fields || []}
              max={COMPARE_MAX}
              onRemove={removeCompare}
              onClose={() => setShowCompare(false)}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
