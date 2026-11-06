import { t } from "../i18n.js";

export default function CompareView({ items = [], fields = [], max = 4, onRemove, onClose }) {
  // 선택된 제품 중 하나라도 값이 있는 필드만 비교 행으로 노출
  const rows = fields.filter((field) =>
    items.some((item) => item.spec?.[field.field] != null && item.spec[field.field] !== ""),
  );
  const hasRoom = items.length < max;
  const columnCount = items.length + (hasRoom ? 1 : 0);

  return (
    <div className="compare-view">
      <header className="compare-head">
        <h2>
          {t("compareTitle")}{" "}
          <span className="compare-sub">
            {items.length}
            {t("itemsSuffix")}
          </span>
        </h2>
        <button type="button" className="btn-ghost" onClick={onClose}>
          {t("backToList")}
        </button>
      </header>

      <div className="compare-table-wrap">
        <table className="compare-table" style={{ "--compare-columns": columnCount }}>
          <colgroup>
            <col className="label-width" />
            {Array.from({ length: columnCount }, (_, index) => (
              <col key={index} className="product-width" />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th className="row-label corner">{t("model")}</th>
              {items.map((item) => (
                <th key={item.title} className="product-col">
                  <button
                    type="button"
                    className="col-remove"
                    title={t("remove")}
                    aria-label={t("removeAria", { name: item.title })}
                    onClick={() => onRemove(item.title)}
                  >
                    ✕
                  </button>
                  <a
                    className={`col-thumb ${item.image_url ? "" : "empty"}`}
                    href={item.url}
                    target="_blank"
                    rel="noopener"
                  >
                    {item.image_url ? <img src={item.image_url} alt={item.title} loading="lazy" /> : t("noImage")}
                  </a>
                  <a className="col-name" href={item.url} target="_blank" rel="noopener">
                    {item.title}
                  </a>
                </th>
              ))}
              {hasRoom ? (
                <th className="product-col add-col">
                  <span className="add-hint">{t("addMoreHint")}</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.field}>
                <th className="row-label" scope="row">
                  {row.label}
                </th>
                {items.map((item) => (
                  <td key={item.title}>{item.spec?.[row.field] ?? "-"}</td>
                ))}
                {hasRoom ? <td className="add-col"></td> : null}
              </tr>
            ))}
            {rows.length === 0 ? (
              <tr>
                <td className="empty-row" colSpan={columnCount + 1}>
                  {t("noSpec")}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  );
}
