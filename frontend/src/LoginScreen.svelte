<script>
  // 위키 계정 로그인 화면
  import BrandLogo from "./BrandLogo.svelte";
  import FloatingActions from "./FloatingActions.svelte";

  export let theme;
  export let wikiHome;
  export let logoUrl;
  export let username = "";
  export let password = "";
  export let error = "";
  export let busy = false;
</script>

<FloatingActions {theme} {wikiHome} on:click />

<main class="login-page">
  <section class="login-panel">
    <BrandLogo {wikiHome} {logoUrl} />
    <h1>AI Extension 로그인</h1>
    <p class="lede">SFF Wiki 계정으로 문서 생성 도구에 접속합니다.</p>

    {#if error}
      <div class="notice error">{error}</div>
    {/if}

    <form class="form-grid" on:submit>
      <label>
        <span>위키 아이디</span>
        <input bind:value={username} type="text" autocomplete="username" required placeholder="위키 사용자 이름" />
      </label>
      <label>
        <span>비밀번호</span>
        <input bind:value={password} type="password" autocomplete="current-password" required placeholder="비밀번호" />
      </label>
      <button class="primary-action" type="submit" disabled={busy}>
        {busy ? "로그인 중..." : "로그인"}
      </button>
    </form>

    <p class="fineprint">비밀번호는 MediaWiki API 인증에만 사용됩니다.</p>
  </section>
</main>
