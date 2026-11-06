import { fmtNum } from "../format.js";

export default function RangeFacet({ facet, value = {}, onChange }) {
  function update(key, raw) {
    const number = raw === "" ? null : Number(raw);
    onChange(facet.field, { ...value, [key]: Number.isNaN(number) ? null : number });
  }

  return (
    <div className="facet">
      <div className="facet-label">
        <span>{facet.label}</span>
        {facet.unit ? <span className="unit">{facet.unit}</span> : null}
      </div>
      <div className="range-row">
        <input
          type="number"
          placeholder={fmtNum(facet.min)}
          value={value.min ?? ""}
          onChange={(event) => update("min", event.target.value)}
        />
        <span className="sep">–</span>
        <input
          type="number"
          placeholder={fmtNum(facet.max)}
          value={value.max ?? ""}
          onChange={(event) => update("max", event.target.value)}
        />
      </div>
      <div className="range-hint">
        {fmtNum(facet.min)} ~ {fmtNum(facet.max)}
      </div>
    </div>
  );
}
