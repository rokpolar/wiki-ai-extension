/** 작은 전역 상태 저장소 — 값이 바뀌면 구독한 React 컴포넌트를 다시 그린다. */

import { useSyncExternalStore } from "react";

export function createStore(initial) {
  const listeners = new Set();
  let version = 0;
  const state = new Proxy(
    { ...initial },
    {
      set(target, key, value) {
        if (target[key] !== value) {
          target[key] = value;
          version += 1;
          listeners.forEach((listener) => listener());
        }
        return true;
      }
    }
  );
  return {
    state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getVersion: () => version
  };
}

export function useStore(store) {
  useSyncExternalStore(store.subscribe, store.getVersion);
}
