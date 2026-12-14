import { StrictMode, lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

const isEmbedMode = new URLSearchParams(window.location.search).has('embed');

const RootView = isEmbedMode
  ? lazy(() => import('./components/EmbedViewer'))
  : lazy(() => import('./App'));

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Suspense
      fallback={
        <div
          style={{
            width: '100vw',
            height: '100vh',
            background: '#0f131a',
          }}
        />
      }
    >
      <RootView />
    </Suspense>
  </StrictMode>
);
