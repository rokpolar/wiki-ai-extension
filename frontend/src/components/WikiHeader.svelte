<script>
  // 위키 대문과 같은 Vector 상단 바 (로고·검색·사용자 메뉴·로그아웃은 위키 쪽 기능을 그대로 쓴다)
  import { absolutizeWikiLinks, loadWikiHeader } from "../lib/wikiHeader.js";

  let host = $state();
  let status = $state("loading");

  $effect(() => {
    let cancelled = false;
    let observer = null;

    loadWikiHeader().then((payload) => {
      if (cancelled || !host) return;
      if (!payload.html) {
        status = "failed";
        return;
      }
      // 서버가 스크립트·이벤트 속성을 제거한 HTML이다 (app/integrations/mediawiki/chrome.py)
      host.innerHTML = payload.html;
      absolutizeWikiLinks(host, payload.wiki_origin);
      status = "ready";

      const syncHeight = () => {
        if (host.offsetHeight > 0) {
          document.documentElement.style.setProperty("--wiki-header-height", `${host.offsetHeight}px`);
        }
      };
      syncHeight();
      observer = new ResizeObserver(syncHeight);
      observer.observe(host);
    });

    return () => {
      cancelled = true;
      observer?.disconnect();
    };
  });
</script>

<div
  class="wiki-chrome-shell"
  class:wiki-chrome-shell-ready={status === "ready"}
  class:wiki-chrome-shell-failed={status === "failed"}
>
  <div class="wiki-chrome-host" bind:this={host} aria-hidden={status !== "ready"}></div>
</div>
