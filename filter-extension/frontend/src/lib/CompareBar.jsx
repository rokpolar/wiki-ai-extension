import { t } from "../i18n.js";

export default function CompareBar({ items = [], max = 4, onRemove, onClear, onCompare }) {
  return (
    <div className="compare-bar" role="region" aria-label={t("compareBarLabel")}>
      <div className="compare-bar-list">
        {items.map((item) => (
          <div key={item.title} className="compare-chip">
            <span className={`chip-thumb ${item.image_url ? "" : "empty"}`}>
              {item.image_url ? <img src={item.image_url} alt={item.title} loading="lazy" /> : null}
            </span>
            <span className="chip-name">{item.title}</span>
            <button
              type="button"
              className="chip-remove"
              title={t("remove")}
              aria-label={t("removeAria", { name: item.title })}
              onClick={() => onRemove(item.title)}
            >
              ✕
            </button>
          </div>
        ))}
        {Array.from({ length: Math.max(0, max - items.length) }, (_, index) => (
          <div key={index} className="compare-chip empty-slot">
            {t("addProduct")}
          </div>
        ))}
      </div>

      <div className="compare-bar-actions">
        <span className="compare-count">
          {items.length} / {max}
        </span>
        <button type="button" className="btn-ghost" onClick={onClear}>
          {t("clearAll")}
        </button>
        <button type="button" className="btn-primary" disabled={items.length < 2} onClick={onCompare}>
          {t("doCompare")}
        </button>
      </div>
    </div>
  );
}
