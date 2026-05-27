/** 테스트 UI용 작업 상태 폴링 + 로그 패널 */

function initTaskStatusUI(options) {
    const {
        statusTextId,
        logBoxId,
        resultContentId,
        wikiLinkId,
        sourceLinkId,
        submitBtnId,
        onSuccess,
    } = options;

    const statusText = document.getElementById(statusTextId);
    const logBox = document.getElementById(logBoxId);
    const resultContent = resultContentId ? document.getElementById(resultContentId) : null;
    const wikiLink = wikiLinkId ? document.getElementById(wikiLinkId) : null;
    const sourceLink = sourceLinkId ? document.getElementById(sourceLinkId) : null;
    const submitBtn = document.getElementById(submitBtnId);

    function renderLogs(logs) {
        if (!logBox || !logs?.length) {
            if (logBox) logBox.textContent = '(로그 없음)';
            return;
        }
        logBox.textContent = logs
            .map((e) => {
                const ts = e.ts ? `[${e.ts}] ` : '';
                const step = e.step ? `(${e.step}) ` : '';
                const lvl = (e.level || 'info').toUpperCase().padEnd(5);
                return `${ts}${lvl} ${step}${e.message}`;
            })
            .join('\n');
        logBox.scrollTop = logBox.scrollHeight;
    }

    function setStatusClass(level) {
        statusText.className =
            level === 'error' ? 'status-error' :
            level === 'warn' ? 'status-warn' :
            level === 'success' ? 'status-success' : 'status-polling';
    }

    function showError(message, data) {
        setStatusClass('error');
        statusText.textContent = message;
        if (data?.logs) renderLogs(data.logs);
        submitBtn.disabled = false;
    }

    async function pollTaskStatus(taskId) {
        try {
            const response = await fetch(`/status/${taskId}`);
            const data = await response.json();

            setStatusClass(data.level || 'info');
            const parts = [`상태: ${data.status}`];
            if (data.step) parts.push(`단계: ${data.step}`);
            if (data.message) parts.push(data.message);
            if (data.status === 'RETRY' && data.retry_count != null) {
                parts.push(`재시도 ${data.retry_count}/${data.max_retries}`);
            }
            statusText.textContent = parts.join(' | ');
            renderLogs(data.logs);

            if (data.status === 'SUCCESS') {
                setStatusClass('success');
                statusText.textContent = '작업 완료';
                if (resultContent) {
                    resultContent.style.display = 'block';
                    resultContent.textContent = JSON.stringify(data.result, null, 2);
                }
                if (wikiLink && data.result?.url) {
                    wikiLink.href = data.result.url;
                    wikiLink.style.display = 'inline-block';
                }
                if (sourceLink && data.result?.source_url) {
                    sourceLink.href = data.result.source_url;
                    sourceLink.style.display = 'inline-block';
                }
                submitBtn.disabled = false;
                if (onSuccess) onSuccess(data);
            } else if (data.status === 'FAILURE') {
                showError(data.message || data.error || '작업 실패', data);
            } else {
                setTimeout(() => pollTaskStatus(taskId), 2000);
            }
        } catch (error) {
            showError(`상태 조회 오류: ${error.message}`);
        }
    }

    return { pollTaskStatus, showError, renderLogs, setStatusClass, statusText };
}
