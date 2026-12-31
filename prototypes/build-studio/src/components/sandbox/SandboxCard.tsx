import type { ReactNode } from 'react';
import { useI18n } from '../../i18n';

/** Titled section used by every tab of the modal; `step` adds the numbered badge. */
export function SandboxCard({ title, step, icon, aside, children }: {
  title: ReactNode; step?: number; icon?: ReactNode; aside?: ReactNode; children: ReactNode;
}) {
  const { t } = useI18n();
  return <section className="sandbox-card">
    <header className="sandbox-card-head">
      {step !== undefined && <span className="sandbox-step" aria-label={t('sandbox.stepAria', { step })}>{step}</span>}
      {icon}
      <h3>{title}</h3>
      {aside}
    </header>
    {children}
  </section>;
}

/** Millimetre input with a visible label and unit. */
export function DimField({ label, ariaLabel, placeholder, value, max, onChange }: {
  label: string; ariaLabel?: string; placeholder: string; value: string; max?: number; onChange: (value: string) => void;
}) {
  return <label className="sandbox-dim">
    <span>{label}</span>
    <span className="sandbox-dim-input">
      <input type="number" className="text-input" aria-label={ariaLabel} placeholder={placeholder} min={1} max={max}
        value={value} onChange={e => onChange(e.target.value)} />
      <span aria-hidden="true">mm</span>
    </span>
  </label>;
}
