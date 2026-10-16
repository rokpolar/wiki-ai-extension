/**
 * 작업 제출·상태 폴링 — 사이드 패널의 "작업 상태"를 채운다.
 *
 * 한 번에 한 작업만 추적한다. 새 작업을 제출하면 이전 폴링은 멈춘다.
 */

import { api, errorText, isTransient } from "./api.js";
import { TERMINAL_STATUSES, createEmptyStatus, statusFromResponse } from "./taskStatus.js";

export const POLL_INTERVAL_MS = 2000;
// 네트워크·서버 오류가 이만큼 연달아 나면 폴링을 멈춘다
const MAX_POLL_FAILURES = 5;

export const task = $state({ ...createEmptyStatus(), busy: false, blinkDraftSave: 0 });

let generation = 0;
let timer = null;

function setStatus(values) {
  Object.assign(task, createEmptyStatus(), values);
}

function stopPolling() {
  generation += 1;
  clearTimeout(timer);
  timer = null;
}

/** 실패를 표시하고, 임시저장을 권할 때는 임시저장 버튼을 깜빡이게 한다. */
export function showFailure(message, { hintDraftSave = false } = {}) {
  setStatus({ visible: true, text: message, level: "error", badge: "실패", progress: 100, failure: message });
  task.busy = false;
  if (hintDraftSave) task.blinkDraftSave += 1;
}

/**
 * Celery 작업 상태를 끝날 때까지 주기적으로 조회한다.
 * @param {string} taskId
 * @param {{failureMessage: string, onSuccess?: (data: object) => void, onFailure?: (data: object) => void | Promise<void>, hintDraftSave?: boolean}} options
 */
export function trackTask(taskId, { failureMessage, onSuccess, onFailure, hintDraftSave = true }) {
  stopPolling();
  const current = generation;
  let failures = 0;

  const poll = async () => {
    let data;
    try {
      data = await api.get(`/tasks/${encodeURIComponent(taskId)}`);
      failures = 0;
    } catch (error) {
      if (current !== generation) return;
      failures += 1;
      if (isTransient(error) && failures < MAX_POLL_FAILURES) {
        timer = setTimeout(poll, POLL_INTERVAL_MS * failures);
        return;
      }
      showFailure(`상태 조회 오류: ${errorText(error)}`, { hintDraftSave });
      return;
    }
    if (current !== generation) return;

    setStatus(statusFromResponse(data, failureMessage));
    if (!TERMINAL_STATUSES.has(data.status)) {
      task.busy = true;
      timer = setTimeout(poll, POLL_INTERVAL_MS);
      return;
    }
    task.busy = false;
    if (data.status === "SUCCESS") {
      onSuccess?.(data);
    } else {
      if (hintDraftSave) task.blinkDraftSave += 1;
      await onFailure?.(data);
    }
  };

  task.busy = true;
  poll();
}

/**
 * 작업을 등록하고 상태 폴링을 시작한다.
 * @param {() => Promise<{task_id: string, queue_id?: string}>} submit
 * @param {{busyMessage: string, failureMessage: string, onSuccess?: (data: object) => void}} options
 * @returns {Promise<boolean>} 등록에 성공했는지
 */
export async function runTask(submit, { busyMessage, failureMessage, onSuccess }) {
  stopPolling();
  setStatus({ visible: true, text: busyMessage, badge: "전송", progress: 6 });
  task.busy = true;
  try {
    const { task_id: taskId } = await submit();
    setStatus({ visible: true, text: "작업을 등록했습니다.", badge: "등록됨", progress: 10 });
    trackTask(taskId, { failureMessage, onSuccess });
    return true;
  } catch (error) {
    showFailure(errorText(error, "작업 등록에 실패했습니다."), { hintDraftSave: true });
    return false;
  }
}
