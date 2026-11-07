// 위키 계정 로그인 화면
import { useState } from "react";

import BrandLogo from "../components/BrandLogo.jsx";
import { errorText } from "../lib/api.js";
import { login } from "../lib/session.js";

export default function LoginPage({ onLoggedIn }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const user = await login(username.trim(), password);
      setPassword("");
      onLoggedIn(user);
    } catch (cause) {
      setError(errorText(cause, "로그인에 실패했습니다."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <section className="login-panel">
        <BrandLogo />
        <h1>SFFWiki 문서 작업실 로그인</h1>
        <p className="lede">SFFWiki 계정으로 비공개 문서 초안을 검토하고 관리합니다.</p>

        {error ? (
          <div className="notice error" role="alert">
            {error}
          </div>
        ) : null}

        <form className="form-grid" onSubmit={submit}>
          <label>
            <span>위키 아이디</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              type="text"
              autoComplete="username"
              required
              placeholder="위키 사용자 이름"
            />
          </label>
          <label>
            <span>비밀번호</span>
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              type="password"
              autoComplete="current-password"
              required
              placeholder="비밀번호"
            />
          </label>
          <button className="primary-action" type="submit" disabled={busy}>
            {busy ? "로그인 중..." : "로그인"}
          </button>
        </form>

        <p className="fineprint">비밀번호는 MediaWiki API 인증에만 사용됩니다.</p>
      </section>
    </main>
  );
}
