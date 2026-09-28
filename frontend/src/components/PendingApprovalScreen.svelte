<script>
  // 가입은 됐지만 운영자 승인 전인 계정에 보여 주는 안내 (작업 화면 자리에 표시)
  import { WIKI_HOME } from "../lib/links.js";
  import BrandLogo from "./BrandLogo.svelte";

  let { username, onLogout } = $props();
</script>

<div class="login-page">
  <section class="login-panel">
    <BrandLogo />
    <h1>승인 대기 중</h1>
    <p class="lede">
      <strong>{username}</strong> 계정은 가입이 완료되었지만, 운영자 승인 전까지 AI Extension을 사용할 수
      없습니다.
    </p>
    <p class="fineprint">승인 후 페이지를 새로고침하세요.</p>
    <div class="form-grid">
      <a class="primary-action wiki-back-btn" href={WIKI_HOME}>위키로 돌아가기</a>
      <button type="button" class="secondary-action" onclick={onLogout}>다른 계정으로 로그인</button>
    </div>
  </section>
</div>
