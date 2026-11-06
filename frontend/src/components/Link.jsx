// 앱 내부 링크 — 클릭하면 페이지를 새로 불러오지 않고 클라이언트 라우팅으로 이동한다
import { appUrl } from "../lib/api.js";
import { navigate } from "../lib/router.js";

export default function Link({ to, children, ...rest }) {
  function handleClick(event) {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(to);
  }

  return (
    <a href={appUrl(to)} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}
