/**
 * SFFWiki Smart 3D Turntable Auto-Embed Loader
 *
 * Usage in MediaWiki:Common.js:
 *   mw.loader.load('/build-studio/embed-loader.js');
 *
 * - Runs only on main-namespace article view pages (wgNamespaceNumber === 0).
 * - Looks up the current article once per content container.
 * - Zero DOM changes when the article has no registered 3D GLB asset.
 * - Uses IntersectionObserver lazy mount + offscreen GPU pause postMessage.
 * - Applies Save-Data and mobile >2.5MB click-to-load guard.
 */
(function () {
  'use strict';

  if (window.__sffStudioEmbedLoaded) return;
  window.__sffStudioEmbedLoaded = true;

  var STUDIO_BASE = '/build-studio';
  var mounts = new Map();
  var MOBILE_SIZE_GUARD_BYTES = 2.5 * 1024 * 1024;

  function getArticleContext() {
    if (window.mw && window.mw.config && typeof window.mw.config.get === 'function') {
      var ns = window.mw.config.get('wgNamespaceNumber');
      var action = window.mw.config.get('wgAction');
      var title = window.mw.config.get('wgTitle');
      if (ns !== 0 || action !== 'view' || !title) return null;
      return { title: String(title) };
    }
    var explicit = document.querySelector('[data-sff-3d-title]');
    if (explicit) {
      var t = explicit.getAttribute('data-sff-3d-title');
      if (t) return { title: t.trim() };
    }
    return null;
  }

  function detectTheme() {
    var roots = [document.documentElement, document.body];
    for (var i = 0; i < roots.length; i++) {
      var root = roots[i];
      if (!root) continue;
      if (root.classList.contains('skin-theme-clientpref-night') ||
          root.classList.contains('theme-dark') || root.getAttribute('data-theme') === 'dark') {
        return 'dark';
      }
      if (root.classList.contains('skin-theme-clientpref-day') ||
          root.classList.contains('theme-light') || root.getAttribute('data-theme') === 'light') {
        return 'light';
      }
    }
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      return 'dark';
    }
    return 'light';
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return '';
    if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  }

  function shouldClickGuard(fileSizeBytes) {
    var conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (conn && conn.saveData) return 'save-data';
    var isMobile =
      (window.matchMedia &&
        (window.matchMedia('(max-width: 768px)').matches ||
          window.matchMedia('(pointer: coarse)').matches)) ||
      window.innerWidth <= 768;
    if (isMobile && fileSizeBytes && fileSizeBytes > MOBILE_SIZE_GUARD_BYTES) {
      return 'mobile-large';
    }
    return null;
  }

  function directChild(container, el) {
    while (el && el.parentElement && el.parentElement !== container) {
      el = el.parentElement;
    }
    return el && el.parentElement === container ? el : null;
  }

  function findWithin(scope, selector) {
    return scope.matches?.(selector) ? scope : scope.querySelector(selector);
  }

  function findMountTarget(content) {
    var scope = content && content.querySelector ? content : document;
    var explicit = findWithin(scope, '[data-sff-3d-embed]') || document.querySelector('[data-sff-3d-embed]');
    if (explicit) return { mode: 'replace', el: explicit, infobox: null };

    var parserOut = findWithin(scope, '#mw-content-text .mw-parser-output') ||
      scope.closest?.('#mw-content-text .mw-parser-output');
    if (!parserOut) return null;

    var infobox = parserOut.querySelector(
      'table.sffwiki-infobox, .sffwiki-infobox, .infobox, table.infobox, .portable-infobox'
    );
    var infoboxChild = directChild(parserOut, infobox);
    if (infoboxChild) {
      return { mode: 'after', el: infoboxChild, infobox: infobox };
    }

    var firstHeading = parserOut.querySelector('.mw-heading2, h2');
    var headingChild = directChild(parserOut, firstHeading);
    if (headingChild) {
      return { mode: 'before', el: headingChild, infobox: null };
    }

    return { mode: 'prepend', el: parserOut, infobox: null };
  }

  function canShareFloat(infobox, container) {
    var float = window.getComputedStyle(infobox).float;
    if (float === 'none' || !float || !infobox.offsetWidth) return false;
    for (var el = infobox.parentElement; el && el.parentElement && el !== container; el = el.parentElement) {
      var css = window.getComputedStyle(el);
      // A float inside a separate formatting context cannot affect the sibling card.
      if (css.display === 'contents') continue;
      if (css.display !== 'block' || css.float !== 'none' ||
          css.overflowX !== 'visible' || css.overflowY !== 'visible' ||
          css.position === 'absolute' || css.position === 'fixed' ||
          /(?:layout|paint|content|strict)/.test(css.contain) ||
          (css.containerType && css.containerType !== 'normal')) return false;
    }
    return el === container;
  }

  function pixelValue(value) {
    return parseFloat(value) || 0;
  }

  function ensureStyles() {
    if (document.getElementById('sffwiki-3d-embed-style')) return;
    var style = document.createElement('style');
    style.id = 'sffwiki-3d-embed-style';
    style.textContent = [
      '.sffwiki-3d-embed-card {',
      '  position: relative;',
      '  display: block;',
      '  overflow: hidden;',
      '  box-sizing: border-box;',
      '  border-radius: 12px;',
      '  height: 360px;',
      '  margin: 0 0 16px 0;',
      '}',
      '.sffwiki-3d-embed-card.sffwiki-3d-embed--beside-infobox {',
      '  display: flow-root;',
      '  width: auto;',
      '}',
      '.sffwiki-3d-embed-card.sffwiki-3d-embed--stacked {',
      '  clear: both;',
      '  width: 100%;',
      '  max-width: 720px;',
      '  height: 320px;',
      '  margin: 12px 0 16px 0;',
      '}',
      '.sffwiki-3d-embed-card.sffwiki-3d-embed--standalone {',
      '  width: 100%;',
      '  max-width: 720px;',
      '  margin: 14px 0 18px 0;',
      '}',
      '@media (max-width: 820px) {',
      '  .sffwiki-3d-embed-card.sffwiki-3d-embed--stacked {',
      '    height: 300px;',
      '  }',
      '  .sffwiki-3d-embed-card.sffwiki-3d-embed--standalone {',
      '    height: 300px;',
      '  }',
      '}',
    ].join('\n');
    document.head.appendChild(style);
  }

  function safeUrl(value, relativeBase, forCss) {
    if (typeof value !== 'string' || /[\u0000-\u0020\u007f\\]/.test(value) ||
        (forCss && /["'()]/.test(value))) return null;
    var relative = value.startsWith('/') && !value.startsWith('//');
    var absolute = /^https?:\/\/[^/?#]+([^?#]*)/i.exec(value);
    if (!relative && !absolute) return null;
    try {
      var path = decodeURIComponent(relative ? value.split(/[?#]/, 1)[0] : absolute[1]);
      if (/(?:^|\/)\.{1,2}(?:\/|$)|[\u0000-\u001f\u007f"'()\\]|%[\da-f]{2}/i.test(path) ||
          path.startsWith('//')) return null;
      var url = new URL(relative ? relativeBase + value : value, window.location.href);
      if (url.username || url.password) return null;
      if (!relative) {
        var sameOrigin = url.origin === window.location.origin;
        var wikiHost = url.hostname === 'sffwiki.org' || url.hostname.endsWith('.sffwiki.org');
        var localFrame = !forCss && sameOrigin && url.protocol === 'http:' &&
          (url.hostname === 'localhost' || url.hostname === '127.0.0.1');
        if (!localFrame && !(url.protocol === 'https:' && (sameOrigin || wikiHost))) return null;
      }
      return url;
    } catch {
      return null;
    }
  }

  function buildEmbedUrl(asset, theme, autoload) {
    var url = safeUrl(asset.embedUrl, '');
    if (!url) {
      url = new URL(STUDIO_BASE + '/', window.location.href);
      url.searchParams.set('embed', asset.kind === 'case' ? 'case' : 'part');
      url.searchParams.set('title', asset.wikiTitle || asset.name || '');
    }
    url.searchParams.set('theme', theme);
    if (autoload) url.searchParams.set('autoload', '1');
    return url;
  }

  function mountWidget(asset, target) {
    ensureStyles();

    var theme = detectTheme();
    var isDark = theme === 'dark';

    var wrapper = document.createElement('section');
    wrapper.className =
      'sffwiki-3d-embed-card ' +
      (target.infobox ? 'sffwiki-3d-embed--beside-infobox' : 'sffwiki-3d-embed--standalone');
    wrapper.setAttribute('aria-label', (asset.wikiTitle || asset.name || '3D 모델') + ' 3D 뷰어');
    wrapper.setAttribute('data-sff-3d-mounted', '');
    var fitObs, updateFit, mountObs, visObs, themeObs;
    var iframe = null;
    var iframeOrigin = null;
    var lastVisible = null;
    var placeholder = null;
    var previewUrl = safeUrl(asset.previewUrl, STUDIO_BASE, true);

    function applyTheme() {
      wrapper.style.border = '1px solid ' + (isDark ? 'rgba(255,255,255,0.12)' : 'rgba(15,23,42,0.12)');
      wrapper.style.background = isDark ? '#0f131a' : '#eef1f6';
      if (placeholder && !previewUrl) placeholder.style.color = isDark ? '#e8edf5' : '#141923';
    }

    function updateTheme() {
      var next = detectTheme();
      if (theme === next) return;
      theme = next;
      isDark = theme === 'dark';
      applyTheme();
      sendTheme();
    }

    applyTheme();

    if (target.mode === 'replace') {
      target.el.innerHTML = '';
      target.el.appendChild(wrapper);
    } else if (target.mode === 'after') {
      target.el.parentNode.insertBefore(wrapper, target.el.nextSibling);
    } else if (target.mode === 'before') {
      target.el.parentNode.insertBefore(wrapper, target.el);
    } else {
      target.el.insertBefore(wrapper, target.el.firstChild);
    }

    if (target.infobox) {
      var infobox = target.infobox;
      var container = wrapper.parentElement;
      updateFit = function () {
        var parentCss = window.getComputedStyle(container);
        var infoCss = window.getComputedStyle(infobox);
        var contentWidth = container.clientWidth -
          pixelValue(parentCss.paddingLeft) - pixelValue(parentCss.paddingRight);
        var occupiedWidth = infobox.offsetWidth +
          pixelValue(infoCss.marginLeft) + pixelValue(infoCss.marginRight);
        var side = window.innerWidth > 820 && contentWidth - occupiedWidth >= 340 &&
          canShareFloat(infobox, container);
        wrapper.classList.toggle('sffwiki-3d-embed--beside-infobox', side);
        wrapper.classList.toggle('sffwiki-3d-embed--stacked', !side);
      };
      updateFit();
      if (typeof ResizeObserver !== 'undefined') {
        fitObs = new ResizeObserver(updateFit);
        fitObs.observe(container);
        fitObs.observe(infobox);
      }
      window.addEventListener('resize', updateFit);
    }

    if (typeof MutationObserver !== 'undefined') {
      themeObs = new MutationObserver(updateTheme);
      var themeAttributes = { attributes: true, attributeFilter: ['class', 'data-theme'] };
      themeObs.observe(document.documentElement, themeAttributes);
      if (document.body) themeObs.observe(document.body, themeAttributes);
    }

    function sendTheme() {
      if (iframe?.contentWindow) {
        iframe.contentWindow.postMessage({ type: 'sff-embed-theme', theme: theme }, iframeOrigin);
      }
    }

    function syncViewer() {
      sendVisibility();
      sendTheme();
    }

    function sendVisibility() {
      if (lastVisible === null || !iframe || !iframe.contentWindow) return;
      iframe.contentWindow.postMessage(
        { type: 'sff-embed-visibility', visible: lastVisible },
        iframeOrigin
      );
    }

    var guardReason = shouldClickGuard(asset.fileSizeBytes);

    function onViewerReady(event) {
      if (event.source !== iframe.contentWindow || event.origin !== iframeOrigin ||
          !event.data || event.data.type !== 'sff-embed-visibility-ready') return;
      syncViewer();
    }

    function createIframe(autoload) {
      if (iframe) return;
      wrapper.innerHTML = '';
      placeholder = null;
      iframe = document.createElement('iframe');
      var url = buildEmbedUrl(asset, theme, autoload);
      iframe.src = url.href;
      iframeOrigin = url.origin;
      iframe.addEventListener('load', syncViewer);
      window.addEventListener('message', onViewerReady);
      iframe.title = (asset.wikiTitle || asset.name || 'SFFWiki') + ' 3D 턴테이블';
      iframe.loading = 'lazy';
      iframe.allow = 'fullscreen';
      iframe.style.cssText = 'width:100%;height:100%;border:0;display:block;';
      wrapper.appendChild(iframe);
    }

    function renderPlaceholder(isGuarded) {
      var sizeText = formatBytes(asset.fileSizeBytes);
      var box = document.createElement('div');
      placeholder = box;
      box.style.cssText = [
        'position:absolute',
        'inset:0',
        'display:flex',
        'flex-direction:column',
        'align-items:center',
        'justify-content:center',
        'gap:10px',
        'padding:16px',
        'text-align:center',
        'color:' + (isDark ? '#e8edf5' : '#141923'),
        'font-family:-apple-system,BlinkMacSystemFont,Pretendard,Segoe UI,Roboto,sans-serif',
      ].join(';');
      if (previewUrl) {
        box.style.background =
          'linear-gradient(rgba(15,19,26,0.45), rgba(15,19,26,0.62)), url("' +
          previewUrl.href +
          '") center/contain no-repeat';
        box.style.color = '#ffffff';
      }

      var titleEl = document.createElement('div');
      titleEl.textContent = (asset.wikiTitle || asset.name || '3D 모델') + ' - 360° 3D 뷰어';
      titleEl.style.cssText = 'font-size:14px;font-weight:650;';
      box.appendChild(titleEl);

      if (isGuarded) {
        var note = document.createElement('div');
        note.textContent =
          guardReason === 'save-data'
            ? '데이터 절약 모드가 활성화되어 있습니다.'
            : '모바일 데이터 보호를 위해 클릭 시 3D 모델을 불러옵니다.';
        note.style.cssText = 'font-size:12px;opacity:0.78;';
        box.appendChild(note);

        var btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = '3D 보기' + (sizeText ? ' (' + sizeText + ')' : '');
        btn.style.cssText = [
          'padding:9px 18px',
          'border-radius:999px',
          'border:none',
          'background:#2563eb',
          'color:#ffffff',
          'font-size:13px',
          'font-weight:650',
          'cursor:pointer',
          'box-shadow:0 6px 18px rgba(37,99,235,0.35)',
        ].join(';');
        btn.addEventListener('click', function () {
          createIframe(true);
        });
        box.appendChild(btn);
      } else {
        var hint = document.createElement('div');
        hint.textContent = '3D 뷰어 준비 중...';
        hint.style.cssText = 'font-size:12px;opacity:0.72;';
        box.appendChild(hint);
      }

      wrapper.appendChild(box);
    }

    renderPlaceholder(Boolean(guardReason));

    if (typeof IntersectionObserver !== 'undefined') {
      // Lazy-mount when approaching viewport (if not click-guarded)
      if (!guardReason) {
        mountObs = new IntersectionObserver(
          function (entries) {
            if (entries[0] && entries[0].isIntersecting) {
              mountObs.disconnect();
              createIframe(false);
            }
          },
          { rootMargin: '200px 0px' }
        );
        mountObs.observe(wrapper);
      }

      // Pause/resume iframe WebGL render loop on scroll out/in (0% GPU offscreen)
      visObs = new IntersectionObserver(
        function (entries) {
          var entry = entries[entries.length - 1];
          if (!entry) return;
          lastVisible = Boolean(entry.isIntersecting);
          sendVisibility();
        },
        { threshold: 0.02 }
      );
      visObs.observe(wrapper);
    } else if (!guardReason) {
      createIframe(false);
    }
    return {
      wrapper: wrapper,
      dispose: function () {
        fitObs?.disconnect();
        mountObs?.disconnect();
        visObs?.disconnect();
        themeObs?.disconnect();
        if (updateFit) window.removeEventListener('resize', updateFit);
        window.removeEventListener('message', onViewerReady);
        iframe?.removeEventListener('load', syncViewer);
        wrapper.remove();
      },
    };
  }

  function boot(content) {
    var ctx = getArticleContext();
    mounts.forEach(function (entry, container) {
      if (!container.isConnected || !entry.target.isConnected || !ctx || entry.title !== ctx.title ||
          (entry.widget && !entry.widget.wrapper.isConnected)) {
        entry.widget?.dispose();
        mounts.delete(container);
      }
    });
    if (!ctx) return;

    var target = findMountTarget(content);
    if (!target) return;
    var container = target.el.closest('#mw-content-text .mw-parser-output') ||
      (target.mode === 'before' || target.mode === 'after' ? target.el.parentElement : target.el);
    if (!container || !container.isConnected || mounts.has(container)) return;

    var entry = { title: ctx.title, target: target.el, widget: null };
    mounts.set(container, entry);
    var url = STUDIO_BASE + '/api/studio/asset-by-page?title=' + encodeURIComponent(ctx.title);

    fetch(url, { credentials: 'omit' })
      .then(function (res) {
        if (!res.ok) {
          if (mounts.get(container) === entry) mounts.delete(container);
          return null;
        }
        return res.json();
      })
      .then(function (data) {
        if (mounts.get(container) !== entry || !container.isConnected) return;
        var current = getArticleContext();
        if (!current || current.title !== entry.title || !target.el.isConnected) {
          mounts.delete(container);
          return;
        }
        if (data && data.found && data.glbUrl) entry.widget = mountWidget(data, target);
      })
      .catch(function () {
        if (mounts.get(container) === entry) mounts.delete(container);
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { boot(); }, { once: true });
  } else {
    boot();
  }

  if (typeof window.mw?.hook === 'function') {
    window.mw.hook('wikipage.content').add(function (content) {
      boot(content?.[0] || content);
    });
  }
})();
