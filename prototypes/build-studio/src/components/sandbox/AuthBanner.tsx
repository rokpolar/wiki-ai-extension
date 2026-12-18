import type { ReactNode } from 'react';
import type { StudioAuthStatus } from '../../api/studioApi';
import { isSafeHttpUrl } from '../../utils/studioConfig';

const DEFAULT_LOGIN_URL = 'https://sffwiki.org/index.php?title=Special:UserLogin';
const DEFAULT_SIGNUP_URL = 'https://sffwiki.org/index.php?title=Special:CreateAccount';

export function AuthBanner({ auth, loading, error, onRefresh }: {
  auth: StudioAuthStatus | null;
  loading: boolean;
  error: string;
  onRefresh: () => void;
}) {
  const loginUrl = auth?.loginUrl && isSafeHttpUrl(auth.loginUrl) ? auth.loginUrl : DEFAULT_LOGIN_URL;
  const signupUrl = auth?.signupUrl && isSafeHttpUrl(auth.signupUrl) ? auth.signupUrl : DEFAULT_SIGNUP_URL;
  const refresh = <button type="button" className="top-btn" disabled={loading} onClick={onRefresh}>
    {loading ? '확인 중…' : '로그인 상태 다시 확인'}
  </button>;
  const links = <>
    <a className="top-btn" href={loginUrl} target="_blank" rel="noopener noreferrer">SFFWiki 로그인 ↗</a>
    <a className="top-btn" href={signupUrl} target="_blank" rel="noopener noreferrer">회원가입 ↗</a>
  </>;
  let tone = 'failure';
  let body: ReactNode;
  if (!auth) {
    body = loading ? 'SFFWiki 로그인 상태를 확인하는 중입니다…' : error || 'SFFWiki 로그인 상태를 확인하지 못했습니다.';
  } else if (auth.authenticated && auth.canPublishImmediately) {
    tone = 'success';
    body = <>SFFWiki 인증 계정 (<strong>{auth.username}</strong>) — 검증 통과 시 즉시 게시됩니다(위키 문서가 없으면 자동 생성).</>;
  } else if (auth.authenticated && auth.canUpload && auth.pending) {
    tone = 'warn';
    body = <>승인 대기(<code>pending</code>) 계정 (<strong>{auth.username}</strong>) — 검수 제출만 가능합니다(관리자 승인 후 공개).
      DCinside <strong>upza</strong> 갤러리 가입 신청이 승인되면 즉시 게시할 수 있습니다.</>;
  } else if (auth.canUpload) {
    return null;
  } else if (auth.authUnavailable) {
    body = 'SFFWiki 로그인 상태를 확인할 수 없습니다. 잠시 후 다시 확인해 주세요.';
  } else if (!auth.authenticated) {
    body = <>3D 모델을 업로드하려면 <strong>SFFWiki 로그인</strong>이 필요합니다. 로그인(또는 가입) 후 이 창에서 로그인 상태를 다시 확인해 주세요.</>;
  } else if (auth.blocked) {
    body = <><strong>{auth.username}</strong> 계정은 차단되어 3D 모델을 업로드할 수 없습니다.</>;
  } else {
    body = '이 계정으로는 업로드할 수 없습니다.';
  }
  const showLinks = !auth || !auth.authenticated;
  return <div className={`sandbox-message ${tone}`} role={tone === 'success' ? 'status' : 'alert'}
    data-testid="studio-auth-banner">
    <span>{body}</span>
    <div className="sandbox-row">{showLinks && links}{refresh}</div>
  </div>;
}
