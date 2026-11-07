import { t } from "../i18n.js";

export default function SearchBox({ value = "", onInput }) {
  return (
    <div className="search-box">
      <input
        type="search"
        placeholder={t("searchPlaceholder")}
        value={value}
        onChange={(event) => onInput(event.target.value)}
      />
    </div>
  );
}
