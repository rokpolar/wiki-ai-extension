import { useEffect, useRef, useState } from 'react';
import { Save, X } from 'lucide-react';
import { useI18n } from '../i18n';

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
  const { t } = useI18n();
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
      aria-label={t('save.aria')}
      onClick={() => {
        if (!saving) onClose();
      }}
    >
      <div className="modal-card save-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Save size={15} />
            <h2>{t('save.title')}</h2>
          </div>
          <button
            type="button"
            className="icon-close-btn"
            disabled={saving}
            onClick={onClose}
            aria-label={t('common.close')}
          >
            <X size={16} />
          </button>
        </div>

        <form className="save-form" onSubmit={(e) => void handleSubmit(e)}>
          {thumbnail && (
            <div className="save-thumb-preview">
              <img src={thumbnail} alt={t('save.thumbAlt')} />
              <span className="save-thumb-badge">{t('save.thumbBadge')}</span>
            </div>
          )}

          <label className="field-group">
            <span>{t('save.buildTitle')}</span>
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
            <span>{t('save.author')}</span>
            <input
              type="text"
              className="text-input"
              maxLength={32}
              value={author}
              disabled={saving}
              placeholder={t('save.authorPlaceholder')}
              onChange={(e) => setAuthor(e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>{t('save.note')}</span>
            <textarea
              className="text-input text-area"
              maxLength={200}
              rows={2}
              value={note}
              disabled={saving}
              placeholder={t('save.notePlaceholder')}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>

          <p className="save-hint">
            {t('save.hintPre')}<code>?build=...</code>{t('save.hintPost')}
          </p>

          <div className="modal-footer">
            <button type="button" className="top-btn" disabled={saving} onClick={onClose}>
              {t('common.cancel')}
            </button>
            <button type="submit" className="top-btn primary" disabled={saving}>
              <Save size={14} /> {saving ? t('topbar.saving') : t('save.submit')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
