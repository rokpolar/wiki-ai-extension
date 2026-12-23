/**
 * 좌측 레일 — 임시저장, 보관함, 작업 상태, 도구 메뉴.
 * 로고, 검색, 사용자 메뉴, 로그아웃은 위쪽 위키 헤더가 맡는다.
 * 활성 메뉴 뒤의 인디케이터는 활성 링크의 실제 위치와 크기를 재서 옮긴다.
 */
import { useEffect, useRef, useState } from "react";

import Link from "./Link.jsx";

export default function SideNav({ navItems, route, pageHeading }) {
  const navRef = useRef(null);
  const [indicator, setIndicator] = useState(null);

  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;

    function update() {
      const index = navItems.findIndex((item) => item.path === route);
      const link = nav.querySelectorAll("a")[index];
      if (!link) {
        setIndicator(null);
        return;
      }
      const navRect = nav.getBoundingClientRect();
      const rect = link.getBoundingClientRect();
      setIndicator({
        width: rect.width,
        height: rect.height,
        transform: `translate3d(${rect.left - navRect.left}px, ${rect.top - navRect.top}px, 0)`
      });
    }

    const frame = requestAnimationFrame(update);
    const observer = new ResizeObserver(update);
    observer.observe(nav);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [navItems, route]);

  return (
    <aside className="wiki-rail" aria-label="도구 내비게이션">
      <p className="rail-menu-heading">도구</p>
      <nav className="side-nav" ref={navRef}>
        <div
          className={`side-nav-indicator ${indicator ? "side-nav-indicator-ready" : ""}`}
          style={indicator ?? undefined}
          aria-hidden="true"
        ></div>
        {navItems.map((item) => (
          <Link
            key={item.path}
            to={item.path}
            className={route === item.path ? "active" : ""}
            aria-current={route === item.path ? "page" : undefined}
          >
            {item.label}
          </Link>
        ))}
      </nav>

      {/* 모바일에서는 레일 맨 위에 현재 화면 제목을 보여 준다 */}
      <div className="rail-top">
        <p className="rail-page-title">{pageHeading}</p>
      </div>
    </aside>
  );
}
