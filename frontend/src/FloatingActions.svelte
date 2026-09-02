<script>
  // 로그인 화면 우상단에 떠 있는 위키 복귀 링크 + 테마 토글
  import ThemeToggleButton from "./ThemeToggleButton.svelte";

  export let theme;
  export let wikiHome;
</script>

<div class="floating-actions">
  <ThemeToggleButton {theme} floating on:click />
  <a class="wiki-back-btn wiki-back-btn-floating" href={wikiHome}>sffwiki로 돌아가기</a>
</div>
