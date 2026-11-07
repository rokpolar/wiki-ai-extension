/** 로그인 세션 상태 — 현재 사용자, 로그인·로그아웃, 세션 만료 감지. */

import { ApiError, api, onUnauthorized } from "./api.js";
import { createStore } from "./store.js";

export const sessionStore = createStore({
  /** @type {{username: string, is_approved: boolean, is_admin: boolean} | null} */
  user: null,
  checked: false,
  expired: false,
  error: ""
});
export const session = sessionStore.state;

onUnauthorized(() => {
  if (session.user) session.expired = true;
});

/**
 * 현재 사용자를 확인한다. bootstrap이면 브라우저의 위키 로그인 쿠키로 세션을 만들어 본다.
 * 로그인하지 않았으면 null.
 */
export async function checkSession({ bootstrap = true } = {}) {
  session.error = "";
  try {
    session.user = await api.get("/auth/me", { query: { bootstrap }, allow401: true });
    session.expired = false;
  } catch (error) {
    session.user = null;
    if (!(error instanceof ApiError && error.status === 401)) session.error = error.message;
  } finally {
    session.checked = true;
  }
  return session.user;
}

export async function login(username, password) {
  const { csrf_token } = await api.get("/auth/csrf");
  const form = new FormData();
  form.set("username", username);
  form.set("password", password);
  session.user = await api.post("/auth/login", { form, allow401: true, headers: { "X-CSRF-Token": csrf_token } });
  session.expired = false;
  session.checked = true;
  return session.user;
}

export async function logout() {
  try {
    await api.post("/auth/logout", { allow401: true });
  } catch {
    // 서버 세션 삭제에 실패해도 화면은 로그아웃 상태로 바꾼다
  }
  session.user = null;
  session.expired = false;
}
