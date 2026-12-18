import { useState } from 'react';

const TOAST_DURATION_MS = 3600;

export interface ToastState {
  toast: string | null;
  showToast: (msg: string) => void;
  /** Persistent (dismissible) notices: deep-link category conflicts, parts dropped on restore. */
  restoreNotices: string[];
  addRestoreNotices: (...messages: Array<string | null>) => void;
  dismissRestoreNotice: (message: string) => void;
}

export function useToast(): ToastState {
  const [toast, setToast] = useState<string | null>(null);
  const [restoreNotices, setRestoreNotices] = useState<string[]>([]);

  const addRestoreNotices = (...messages: Array<string | null>) => {
    const next = messages.filter((message): message is string => Boolean(message));
    if (next.length) setRestoreNotices((prev) => [...prev, ...next.filter((message) => !prev.includes(message))]);
  };

  const dismissRestoreNotice = (message: string) => {
    setRestoreNotices((prev) => prev.filter((item) => item !== message));
  };

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, TOAST_DURATION_MS);
  };

  return { toast, showToast, restoreNotices, addRestoreNotices, dismissRestoreNotice };
}
