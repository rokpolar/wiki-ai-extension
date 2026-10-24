<script>
  // 세션이 끊겼거나 서버에 닿지 않을 때 보여 주는 안내 (작업 화면 자리에 표시)
  import BrandLogo from "./BrandLogo.svelte";

  let {
    message = "세션이 만료되었습니다. 다시 로그인해 주세요.",
    actionLabel = "로그인 화면으로 이동",
    onAction
  } = $props();
</script>

<div class="login-page">
  <section class="login-panel">
    <BrandLogo />
    <h1>SFFWiki 문서 작업실</h1>
    <p class="lede" role="alert">{message}</p>
    <button type="button" class="primary-action" onclick={onAction}>{actionLabel}</button>
  </section>
</div>
