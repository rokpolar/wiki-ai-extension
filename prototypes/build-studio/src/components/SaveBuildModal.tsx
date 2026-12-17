import { useEffect, useRef, useState } from 'react';
import { Save, X } from 'lucide-react';

export interface SaveBuildDraft {
  title: string;
  author: string;
  note: string;
}

interface SaveBuildModalProps {
  open: boolean;
  defaultTitle: string;
  thumbnail: string | null;
  saving: boolean;
  onClose: () => void;
  onSubmit: (draft: SaveBuildDraft) => Promise<void>;
}

const AUTHOR_STORAGE_KEY = 'sffwiki_studio_author';

export function SaveBuildModal({
  open,
  defaultTitle,
  thumbnail,
  saving,
  onClose,
  onSubmit,
}: SaveBuildModalProps) {
  const [title, setTitle] = useState(defaultTitle);
  const [author, setAuthor] = useState(() => {
    try {
      return window.localStorage.getItem(AUTHOR_STORAGE_KEY) ?? '';
    } catch {
      return '';
    }
  });
  const [note, setNote] = useState('');
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open && !wasOpenRef.current) {
      setTitle(defaultTitle);
      setNote('');
    }
    wasOpenRef.current = open;
  }, [open, defaultTitle]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, saving, onClose]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedAuthor = author.trim().slice(0, 32);
    try {
      if (trimmedAuthor) {
        window.localStorage.setItem(AUTHOR_STORAGE_KEY, trimmedAuthor);
      }
    } catch {
      // ignore storage errors
    }
    await onSubmit({
      title: (title.trim() || defaultTitle).slice(0, 120),
      author: trimmedAuthor,
      note: note.trim().slice(0, 200),
    });
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="빌드 저장 및 공유"
      onClick={() => {
        if (!saving) onClose();
      }}
    >
      <div className="modal-card save-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Save size={15} />
            <h2>빌드 저장 · 갤러리 공유</h2>
          </div>
          <button
            type="button"
            className="icon-close-btn"
            disabled={saving}
            onClick={onClose}
            aria-label="닫기"
          >
            <X size={16} />
          </button>
        </div>

        <form className="save-form" onSubmit={(e) => void handleSubmit(e)}>
          {thumbnail && (
            <div className="save-thumb-preview">
              <img src={thumbnail} alt="현재 3D 뷰포트 미리보기" />
              <span className="save-thumb-badge">갤러리 썸네일 자동 캡처</span>
            </div>
          )}

          <label className="field-group">
            <span>빌드 제목</span>
            <input
              type="text"
              className="text-input"
              maxLength={120}
              value={title}
              disabled={saving}
              placeholder={defaultTitle}
              onChange={(e) => setTitle(e.target.value)}
              autoFocus
            />
          </label>

          <label className="field-group">
            <span>작성자 닉네임 (선택)</span>
            <input
              type="text"
              className="text-input"
              maxLength={32}
              value={author}
              disabled={saving}
              placeholder="예: SFF빌더"
              onChange={(e) => setAuthor(e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>빌드 메모 (선택 · 최대 200자)</span>
            <textarea
              className="text-input text-area"
              maxLength={200}
              rows={2}
              value={note}
              disabled={saving}
              placeholder="예: 저소음 배기 세팅 / 2.5슬롯 스파인 기준"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>

          <p className="save-hint">
            저장된 빌드는 고유 공유 URL(<code>?build=...</code>)이 생성되며, 사용자 빌드 갤러리에도 표시됩니다.
          </p>

          <div className="modal-footer">
            <button type="button" className="top-btn" disabled={saving} onClick={onClose}>
              취소
            </button>
            <button type="submit" className="top-btn primary" disabled={saving}>
              <Save size={14} /> {saving ? '저장 중...' : '저장하고 링크 복사'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
