import SpecBar from "./SpecBar.jsx";
import { fmtWithUnit } from "../format.js";
import { t } from "../i18n.js";

function skuSummary(sku) {
  const tags = sku.tags || {};
  const parts = [];
  if (tags["용량"]?.length) parts.push(`${tags["용량"].join(" / ")} GB`);
  if (tags["동작 클럭"]?.length) parts.push(`${tags["동작 클럭"].join(" / ")} MT/s`);
  if (tags["램 타이밍"]?.length) parts.push(tags["램 타이밍"].join(" / "));
  if (tags["동작 전압"]?.length) parts.push(`${tags["동작 전압"].join(" / ")} V`);
  return parts.join(" · ");
}

export default function ProductCard({ item, card, ranges, selected = false, disabled = false, onToggleCompare }) {
  const badges = (card?.card_tags || []).flatMap((field) => item.tags?.[field] || []).slice(0, 4);
  const metricLabel = card?.card_metric;
  const metricValue = metricLabel ? item.num?.[metricLabel] : null;
  const metricUnit = metricLabel ? ranges?.[metricLabel]?.unit : null;
  const specBars = (card?.spec_bars || [])
    .map((bar) => ({
      ...bar,
      value: item.num?.[bar.field],
      min: ranges?.[bar.field]?.min ?? 0,
      max: ranges?.[bar.field]?.max ?? 0,
    }))
    .filter((bar) => bar.value != null);

  return (
    <div className={`card ${selected ? "selected" : ""}`}>
      {onToggleCompare ? (
        <button
          type="button"
          className={`compare-toggle ${selected ? "on" : ""}`}
          disabled={disabled && !selected}
          aria-pressed={selected}
          title={selected ? t("compareRemoveTitle") : t("compareAddTitle")}
          onClick={() => onToggleCompare(item)}
        >
          {selected ? t("compareAdded") : t("compareAdd")}
        </button>
      ) : null}
      <a className={`thumb ${item.image_url ? "" : "empty"}`} href={item.url} target="_blank" rel="noopener">
        {item.image_url ? <img src={item.image_url} alt={item.title} loading="lazy" /> : t("noImage")}
      </a>
      <div className="card-main">
        <a className="title" href={item.url} target="_blank" rel="noopener">
          {item.title}
        </a>
        {badges.length ? (
          <div className="badges">
            {badges.map((badge) => (
              <span key={badge} className="badge">
                {badge}
              </span>
            ))}
          </div>
        ) : null}
      </div>
      <div className="card-specs">
        {(card?.card_fields || []).map((field) =>
          item.display?.[field] ? (
            <p key={field} className="card-spec-row">
              <strong>{field}</strong> {item.display[field]}
            </p>
          ) : null,
        )}
        {(card?.spec_bars || []).map((bar) =>
          item.num?.[bar.field] == null && item.display?.[bar.field] ? (
            <p key={bar.field} className="card-spec-row">
              <strong>{bar.label || bar.field}</strong> {item.display[bar.field]}
            </p>
          ) : null,
        )}
        {item.skus?.length ? (
          <details className="sku-details">
            <summary>{t("skuCount", { count: item.skus.length })}</summary>
            <ul>
              {item.skus.map((sku) => (
                <li key={sku.sku}>
                  <strong>{sku.sku}</strong>
                  <br />
                  {skuSummary(sku)}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        {metricValue != null ? (
          <div className="metric">
            <strong>{fmtWithUnit(metricValue, metricUnit)}</strong> · {metricLabel}
          </div>
        ) : null}
        {specBars.map((bar) => (
          <SpecBar
            key={bar.field}
            label={bar.label || bar.field}
            value={bar.value}
            unit={bar.unit}
            min={bar.min}
            max={bar.max}
          />
        ))}
      </div>
    </div>
  );
}
