// 로그인, 안내 화면 상단의 sffwiki 로고
import { LOGO_URL, WIKI_HOME } from "../lib/links.js";

export default function BrandLogo() {
  return (
    <a className="brand-logo" href={WIKI_HOME}>
      <img className="brand-logo-icon" src={LOGO_URL} alt="" width="50" height="50" />
      <span className="brand-logo-wordmark">sffwiki</span>
    </a>
  );
}
