// 위키 대문과 같은 Vector 상단 바 (로고, 검색, 사용자 메뉴, 로그아웃은 위키 쪽 기능을 그대로 쓴다)
import { useEffect, useRef, useState } from "react";

import { absolutizeWikiLinks, loadWikiHeader } from "../lib/wikiHeader.js";

export default function WikiHeader() {
  const hostRef = useRef(null);
  const [status, setStatus] = useState("loading");

  useEffect(() => {
    let cancelled = false;
    let observer = null;

    loadWikiHeader().then((payload) => {
      const host = hostRef.current;
      if (cancelled || !host) return;
      if (!payload.html) {
        setStatus("failed");
        return;
      }
      // 서버가 스크립트, 이벤트 속성을 제거한 HTML이다 (app/integrations/mediawiki/chrome.py)
      host.innerHTML = payload.html;
      absolutizeWikiLinks(host, payload.wiki_origin);
      setStatus("ready");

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
  }, []);

  const stateClass =
    status === "ready" ? "wiki-chrome-shell-ready" : status === "failed" ? "wiki-chrome-shell-failed" : "";

  return (
    <div className={`wiki-chrome-shell ${stateClass}`}>
      <div className="wiki-chrome-host" ref={hostRef} aria-hidden={status !== "ready"}></div>
    </div>
  );
}
