import { fmtWithUnit } from "../format.js";

export default function SpecBar({ label, value, unit, min = 0, max = 0 }) {
  if (value == null) return null;
  const percent = max > min ? Math.max(4, Math.min(100, ((value - min) / (max - min)) * 100)) : 0;

  return (
    <div className="specbar">
      <div className="specbar-top">
        <span>{label}</span>
        <span>{fmtWithUnit(value, unit)}</span>
      </div>
      <div className="track">
        <div className="fill" style={{ width: `${percent}%` }}></div>
      </div>
    </div>
  );
}
