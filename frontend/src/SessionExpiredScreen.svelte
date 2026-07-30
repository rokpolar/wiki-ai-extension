<script>
  // 세션이 끊겨 다시 로그인해야 하는 상태를 알리는 화면
  import BrandLogo from "./BrandLogo.svelte";
  import FloatingActions from "./FloatingActions.svelte";

  export let theme;
  export let wikiHome;
  export let logoUrl;
  export let loginUrl;
</script>

<FloatingActions {theme} {wikiHome} on:click />

<main class="login-page">
  <section class="login-panel">
    <BrandLogo {wikiHome} {logoUrl} />
    <h1>AI Extension 로그인</h1>
    <p class="lede">세션이 만료되었습니다. 다시 로그인해 주세요.</p>
    <a class="primary-action" href={loginUrl}>로그인 화면으로 이동</a>
  </section>
</main>
