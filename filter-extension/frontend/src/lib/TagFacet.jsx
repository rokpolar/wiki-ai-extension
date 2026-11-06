export default function TagFacet({ facet, selected = [], onToggle }) {
  return (
    <div className="facet">
      <div className="facet-label">
        <span>{facet.label}</span>
        {facet.unit ? <span className="unit">{facet.unit}</span> : null}
      </div>
      <div className="tag-list">
        {facet.options.map((option) => (
          <button
            key={option.value}
            type="button"
            aria-pressed={selected.includes(option.value)}
            className={`tag-btn ${selected.includes(option.value) ? "on" : ""}`}
            onClick={() => onToggle(facet.field, option.value)}
          >
            {option.value}
            <span className="count">{option.count}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
