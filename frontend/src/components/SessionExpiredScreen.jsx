// 세션이 끊겼거나 서버에 닿지 않을 때 보여 주는 안내 (작업 화면 자리에 표시)
import BrandLogo from "./BrandLogo.jsx";

export default function SessionExpiredScreen({
  message = "세션이 만료되었습니다. 다시 로그인해 주세요.",
  actionLabel = "로그인 화면으로 이동",
  onAction
}) {
  return (
    <div className="login-page">
      <section className="login-panel">
        <BrandLogo />
        <h1>SFFWiki 문서 작업실</h1>
        <p className="lede" role="alert">
          {message}
        </p>
        <button type="button" className="primary-action" onClick={onAction}>
          {actionLabel}
        </button>
      </section>
    </div>
  );
}
