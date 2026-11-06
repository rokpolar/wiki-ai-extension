import RangeFacet from "./RangeFacet.jsx";
import SearchBox from "./SearchBox.jsx";
import TagFacet from "./TagFacet.jsx";
import { t } from "../i18n.js";

export default function FacetSidebar({
  facets = [],
  currencies = [],
  currency = "",
  onCurrency,
  search = "",
  tagFilters = {},
  rangeFilters = {},
  onSearch,
  onToggleTag,
  onRange,
  onReset,
  onClose,
  hasActiveFilters = false,
}) {
  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <h2>{t("filter")}</h2>
        <div className="sidebar-head-actions">
          {hasActiveFilters ? <button onClick={onReset}>{t("reset")}</button> : null}
          <button className="sidebar-close" onClick={onClose} aria-label={t("closeFilters")}>
            ✕
          </button>
        </div>
      </div>

      <SearchBox value={search} onInput={onSearch} />

      {currencies.length ? (
        <label className="facet">
          <span>{t("priceCurrency")}</span>
          <select value={currency} onChange={(event) => onCurrency(event.target.value)}>
            {currencies.map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      <div className="facets">
        {facets.map((facet) => {
          if (facet.widget === "tags") {
            return (
              <TagFacet
                key={facet.field}
                facet={facet}
                selected={tagFilters[facet.field] || []}
                onToggle={onToggleTag}
              />
            );
          }
          if (facet.widget === "range" || facet.widget === "dimensions") {
            return (
              <RangeFacet
                key={facet.field}
                facet={facet}
                value={rangeFilters[facet.field] || {}}
                onChange={onRange}
              />
            );
          }
          return null;
        })}
      </div>

      {facets.length === 0 ? <p className="notice">{t("noFacets")}</p> : null}
    </aside>
  );
}
