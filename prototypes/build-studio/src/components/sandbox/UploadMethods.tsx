import { Copy } from 'lucide-react';
import type { SubmissionType } from '../../api/studioApi';

export function copyText(text: string, onCopyToast: (msg: string) => void, done: string) {
  navigator.clipboard.writeText(text).then(
    () => onCopyToast(done),
    () => onCopyToast('클립보드 복사에 실패했습니다.'),
  );
}

export function UploadMethods({ mode, canPublish, gptPrompt, codexPrompt, onCopyToast, onOpenPromptTab }: {
  mode: SubmissionType;
  canPublish: boolean;
  gptPrompt: string;
  codexPrompt: string;
  onCopyToast: (msg: string) => void;
  onOpenPromptTab: () => void;
}) {
  const action = mode === 'update' ? '수정' : '생성';
  return <div className="sandbox-methods" data-testid="upload-methods">
    <section className="sandbox-method">
      <strong>방법 1 · SFFWiki GPT 플러그인 (생성 ~ {canPublish ? '게시' : '검수 제출'} 일괄 진행)</strong>
      <ol>
        <li>승인된 SFFWiki 계정으로 ChatGPT의 SFFWiki 플러그인을 연결합니다.</li>
        <li>아래 요청 문구를 붙여넣으면 GPT가 모델을 {action}하고 4면 검수 시트로 확인합니다.</li>
        <li>{canPublish
          ? '검증을 통과하면 바로 게시됩니다 (승인 회원 · 위키 문서가 없으면 자동 생성).'
          : '승인 대기 계정은 검수 대기열로 제출되고 관리자 승인 후 공개됩니다.'}</li>
      </ol>
      <button type="button" className="top-btn" onClick={() => copyText(gptPrompt, onCopyToast,
        'ChatGPT 요청 문구를 복사했습니다.')}>
        <Copy size={13} /> ChatGPT 요청 문구 복사
      </button>
    </section>
    <section className="sandbox-method">
      <strong>방법 2 · Codex / AI 코딩 에이전트 프롬프트 → 파일 검수 &amp; 업로드</strong>
      <ol>
        <li>프롬프트를 복사해 Codex(또는 AI 코딩 에이전트)에 붙여넣고 제품 사진·링크·자료{mode === 'update' ? '·기존 .glb' : ''}를 함께 줍니다.</li>
        <li>에이전트가 만든 build.py로 .glb(또는 .blend 등)를 생성합니다.</li>
        <li>아래에서 파일을 올려 데이텀 v2 검수·장착 프리뷰 후 제출합니다.</li>
      </ol>
      <div className="sandbox-row">
        <button type="button" className="top-btn" onClick={() => copyText(codexPrompt, onCopyToast,
          'Codex 모델링 프롬프트를 복사했습니다.')}>
          <Copy size={13} /> Codex 프롬프트 복사
        </button>
        <button type="button" className="top-btn" onClick={onOpenPromptTab}>프롬프트 보기·편집</button>
      </div>
    </section>
  </div>;
}
