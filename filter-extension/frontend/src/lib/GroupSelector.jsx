import { t } from "../i18n.js";

export default function GroupSelector({ groups = [], current = "", onSelect }) {
  return (
    <div className="group-select">
      <label htmlFor="group-select-input">{t("group")}</label>
      <select id="group-select-input" value={current} onChange={(event) => onSelect(event.target.value)}>
        {groups.map((group) => (
          <option key={group.name} value={group.name}>
            {group.label}
            {group.count ? ` · ${group.count}` : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
