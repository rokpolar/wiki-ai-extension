<script>
  // 로그인·안내 화면 우상단에 떠 있는 위키 복귀 링크 + 테마 토글
  import { WIKI_HOME } from "../lib/links.js";
  import ThemeToggleButton from "./ThemeToggleButton.svelte";
</script>

<div class="floating-actions">
  <ThemeToggleButton floating />
  <a class="wiki-back-btn wiki-back-btn-floating" href={WIKI_HOME}>sffwiki로 돌아가기</a>
</div>
