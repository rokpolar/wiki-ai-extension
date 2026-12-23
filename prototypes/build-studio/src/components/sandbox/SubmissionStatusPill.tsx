import type { SubmissionStatus } from '../../api/studioApi';
import { useI18n } from '../../i18n';

const STATUS_TONE = { draft: 'warn', pending: 'warn', approved: 'pass', rejected: 'fail' } as const;

export function SubmissionStatusPill({ status }: { status: SubmissionStatus }) {
  const { t } = useI18n();
  return <span className={`verdict-pill ${STATUS_TONE[status]}`}>{t(`sandbox.queue.status.${status}`)}</span>;
}
