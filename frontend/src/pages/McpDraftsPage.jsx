import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { api, appUrl } from "../lib/api.js";
import { createDraftWorkspace } from "../lib/mcpDrafts.js";
import { registerNavigationGuard } from "../lib/router.js";
import { session, sessionStore } from "../lib/session.js";
import { useStore } from "../lib/store.js";

const STATUS_OPTIONS = ["drafted", "validated", "preview_verified", "approval_required", "awaiting_approval",
  "approval_unavailable", "approval_rejected", "publishing", "published", "stale", "failed"];

function LeaveDialog({ workspace, busy, onResolve }) {
  const dialogRef = useRef(null);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    const previous = document.activeElement;
    dialog.showModal();
    dialog.querySelector("button")?.focus();
    return () => {
      dialog.close();
      previous?.focus?.();
    };
  }, []);

  return (
    <div className="navigation-scrim">
      <dialog
        className="navigation-dialog"
        ref={dialogRef}
        aria-labelledby="leave-title"
        onCancel={(event) => {
          event.preventDefault();
          onResolve("stay");
        }}
      >
        <h2 id="leave-title">저장하지 않은 수정 내용이 있습니다</h2>
        <p>초안을 저장한 뒤 이동하거나 변경 내용을 버릴 수 있습니다.</p>
        {session.expired ? (
          <>
            <p>세션이 만료되어 저장할 수 없습니다. 수정 내용을 복사하거나 계속 편집한 뒤 다시 로그인할 수 있습니다.</p>
            <button onClick={() => workspace.copyText()}>수정 내용 복사</button>
          </>
        ) : null}
        {workspace.failure ? <p role="alert">{workspace.failure}</p> : null}
        <button disabled={busy || session.expired} onClick={() => onResolve("save")}>
          초안 저장 후 이동
        </button>
        <button disabled={busy} onClick={() => onResolve("discard")}>
          버리고 이동
        </button>
        <button disabled={busy} onClick={() => onResolve("stay")}>
          계속 편집
        </button>
      </dialog>
    </div>
  );
}

function DraftList({ workspace, categories }) {
  const { filters, listing } = workspace;
  const bind = (key) => ({
    value: filters[key],
    onChange: (event) => workspace.setFilter(key, event.target.value)
  });

  return (
    <section>
      <h2>내 MCP 초안 목록</h2>
      <form
        className="filters"
        onSubmit={(event) => {
          event.preventDefault();
          workspace.loadList("", true);
        }}
      >
        <label>제목 검색<input {...bind("title")} placeholder="Meshlicious" /></label>
        <label>
          상태
          <select {...bind("status")}>
            <option value="">전체</option>
            {STATUS_OPTIONS.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <label>
          카테고리
          <select {...bind("category")}>
            <option value="">전체</option>
            {categories.map((category) => <option key={category.id} value={category.id}>{category.label}</option>)}
          </select>
        </label>
        <label>
          문서 유형
          <select {...bind("mode")}>
            <option value="">전체</option>
            <option value="new">신규</option>
            <option value="edit">수정</option>
          </select>
        </label>
        <label>
          공개 게시
          <select {...bind("completed")}>
            <option value="">전체</option>
            <option value="true">게시 완료</option>
            <option value="false">미게시</option>
          </select>
        </label>
        <label>
          정렬
          <select {...bind("sort")}>
            <option value="updated_desc">최근 수정</option>
            <option value="updated_asc">오래된 수정</option>
            <option value="created_desc">최근 생성</option>
            <option value="created_asc">오래된 생성</option>
            <option value="title_asc">제목 오름차순</option>
            <option value="title_desc">제목 내림차순</option>
          </select>
        </label>
        <label>생성일 시작 (UTC)<input type="date" {...bind("created_after")} /></label>
        <label>생성일 종료 (UTC)<input type="datetime-local" {...bind("created_before")} /></label>
        <label>수정일 시작 (UTC)<input type="date" {...bind("updated_after")} /></label>
        <label>수정일 종료 (UTC)<input type="datetime-local" {...bind("updated_before")} /></label>
        <button disabled={workspace.listBusy}>조회/새로고침</button>
      </form>
      {workspace.listFailure ? <p className="notice error" role="alert">{workspace.listFailure}</p> : null}
      {workspace.listBusy ? <p role="status">목록 조회 중...</p> : null}
      {listing ? (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>문서 / Draft</th><th>상태</th><th>검토/게시</th><th>승인/충돌</th><th>수정 시각</th></tr>
              </thead>
              <tbody>
                {listing.drafts.map((item) => (
                  <tr key={item.draft_id}>
                    <td>
                      <button
                        className="secondary-action"
                        disabled={workspace.busy || workspace.dirty}
                        onClick={() => workspace.load(item.draft_id)}
                      >
                        {item.page_title}
                      </button>
                      <small>{item.draft_id} / {item.mode} / {item.category || "미분류"}</small>
                    </td>
                    <td>{item.status}</td>
                    <td>
                      {item.completed
                        ? `공개 게시 revision ${item.published_revision_id}`
                        : item.review_completed ? "비공개 검토 완료" : "미게시, 검토 중"}
                    </td>
                    <td>
                      {item.approval_status}
                      <br />
                      {item.stale === null ? "위키 상태 미확인" : item.stale ? item.stale_reason : "충돌 없음"}
                    </td>
                    <td>{workspace.formatDate(item.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!listing.drafts.length ? <p>조건에 맞는 초안이 없습니다.</p> : null}
          <div className="actions">
            <button
              className="secondary-action"
              disabled={workspace.listBusy || !workspace.previousCursors.length}
              onClick={workspace.previousPage}
            >
              이전
            </button>
            <span>{workspace.previousCursors.length + 1} 페이지 / 최대 20건</span>
            <button
              className="secondary-action"
              disabled={workspace.listBusy || !listing.next_cursor}
              onClick={workspace.nextPage}
            >
              다음
            </button>
          </div>
        </>
      ) : null}
    </section>
  );
}

function RecordComparison({ workspace }) {
  const { draft, recordChoices, selectedRecord } = workspace;
  return (
    <details>
      <summary>기존 Record 비교, 명시적 연결</summary>
      <p>제목 후보만으로 같은 제품이라고 판단하지 않습니다. 원문 인포박스와 제조사, 모델, 리비전, 출처를 직접 비교한 뒤 선택하세요. 승인과는 별개입니다.</p>
      <label>
        비교할 Record
        <select
          value={workspace.selectedRecordId}
          onChange={(event) => workspace.selectRecord(event.target.value)}
        >
          <option value="">선택하지 않음</option>
          {recordChoices.map((candidate) => (
            <option key={candidate.product_id} value={candidate.product_id}>{candidate.product_id}</option>
          ))}
        </select>
      </label>
      <pre>{JSON.stringify({ infobox: draft.infobox_original, record: selectedRecord }, null, 2)}</pre>
      <label>
        <input
          type="checkbox"
          checked={workspace.recordCompared}
          onChange={(event) => workspace.setRecordCompared(event.target.checked)}
          disabled={!selectedRecord}
        />{" "}
        이 Record의 제품 동일성과 내용을 비교했습니다. 선택한 hash로 새 검증 버전에 연결합니다.
      </label>
      <p>확인 후 ‘최신 정책으로 재검증’을 누르세요. 내용, Record가 바뀌면 최신 버전과 다시 비교합니다. 별도 검토 설명은 필요하지 않습니다.</p>
    </details>
  );
}

function DraftSummary({ workspace }) {
  const { draft, readiness, recordChoices, selectedRecord } = workspace;
  const showRecordComparison = recordChoices.length > 0 && (!draft.record_hash || selectedRecord?.record_hash !== draft.record_hash);

  return (
    <section>
      <h2>{draft.page_title}</h2>
      {draft.native_draft ? (
        <p>
          공개 공용 초안 / <a href={draft.native_draft.url} target="_blank" rel="noreferrer">위키에서 보기, 편집, 이력 확인</a> / revision {draft.native_draft.revision_id}
        </p>
      ) : <p>기존 비공개 초안</p>}
      <p>{draft.mode === "new" ? "신규 문서" : "기존 문서 수정"} / 상태: {draft.status} / 승인: {draft.approval.status}</p>
      <p>정책 {draft.policy_version} / 스키마 {draft.schema_version} / 기준 revision {draft.base_revision_id ?? "없음"}</p>
      <p className="hash">
        Draft {draft.draft_id}<br />내용 hash {draft.content_hash}<br />Record hash {draft.record_hash || "연결 없음"}
      </p>
      {readiness.error_code ? (
        <div className="notice error">
          {readiness.error_code}{readiness.stale_reason ? `: ${readiness.stale_reason}` : ""}
          <br />다음 단계: {readiness.next_action}
        </div>
      ) : null}
      {!draft.native_draft ? (
        readiness.automatic_edit_publication
          ? <p>자동 수정이 허용된 계정의 기존 제품 문서입니다. 검증을 통과하면 개별 승인 없이 게시할 수 있습니다.</p>
          : <p>‘문서 승인’은 승인 기록만 저장합니다. ‘승인된 초안 게시’를 눌러야 위키에 저장합니다.</p>
      ) : null}
      {showRecordComparison ? <RecordComparison workspace={workspace} /> : null}
      {draft.publication_attempt?.error_code ? (
        <p>게시 시도: {draft.publication_attempt.status} / {draft.publication_attempt.error_code}. ‘게시 확인/재시도’는 먼저 실제 게시 이력을 확인합니다.</p>
      ) : null}
      {draft.publication?.revision_id ? (
        <p><a href={draft.page_url} target="_blank" rel="noreferrer">게시된 문서 보기</a> / revision {draft.publication.revision_id}</p>
      ) : null}
      {!draft.native_draft ? (
        <p><a href={draft.edit_url} target="_blank" rel="noreferrer">MediaWiki 편집 화면 열기</a> - 원문을 복사해 직접 검토/게시할 수 있습니다.</p>
      ) : null}
    </section>
  );
}

function ReviewWorkspace({ workspace }) {
  const { draft, readiness } = workspace;
  const published = draft.status === "published";
  const locked = workspace.busy || workspace.dirty;

  return (
    <section className="review-workspace" aria-label="초안 미리보기와 수정">
      <div className="review-heading">
        <div>
          <h2>위키 화면으로 검토/수정</h2>
          <p>실제 SFFWiki의 틀, 스타일로 렌더링합니다. 미리보기와 초안 저장은 위키에 게시하지 않습니다.</p>
        </div>
        <a href={draft.page_url} target="_blank" rel="noreferrer">현재 위키 문서 보기 ↗</a>
      </div>
      <div className="review-toolbar">
        <button
          className="secondary-action"
          disabled={workspace.busy || workspace.renderBusy || !workspace.editorText.trim()}
          onClick={() => workspace.refreshPreview()}
        >
          미리보기 갱신
        </button>
        <button
          disabled={workspace.busy || !workspace.editable || !workspace.dirty || !workspace.editorText.trim()}
          onClick={workspace.saveEdits}
        >
          수정 내용 새 버전으로 저장
        </button>
        <button className="secondary-action" disabled={workspace.busy || !workspace.dirty} onClick={workspace.discardEdits}>
          수정 취소
        </button>
        <button className="secondary-action" onClick={workspace.copyText}>원문 복사</button>
      </div>
      {workspace.dirty ? (
        <p className="notice info" role="status">저장하지 않은 수정 내용이 있습니다. 새 버전으로 저장한 뒤 승인/게시할 수 있습니다.</p>
      ) : null}
      {workspace.renderFailure ? (
        <p className="notice error" role="alert">{workspace.renderFailure} 원문은 그대로 유지됩니다. 미리보기를 다시 갱신하세요.</p>
      ) : null}
      <div className="actions review-decisions">
        <button className="secondary-action" disabled={locked || published} onClick={workspace.revalidate}>
          최신 정책으로 재검증
        </button>
        <button disabled={locked || !readiness.ready || published} onClick={() => workspace.decide("approve")}>
          문서 승인
        </button>
        <button
          className="secondary-action"
          disabled={locked || !readiness.ready || published}
          onClick={() => workspace.decide("reject")}
        >
          승인 거절
        </button>
        <button
          disabled={locked || !readiness.ready || (readiness.approval_required && !draft.publication_attempt) || published}
          onClick={() => workspace.command("publish", { content_hash: draft.content_hash })}
        >
          {draft.publication_attempt ? "게시 확인/재시도" : "승인된 초안 게시"}
        </button>
      </div>
      <div className="review-grid">
        <div className="source-pane">
          <label htmlFor="draft-wikitext">위키텍스트 수정{workspace.editable ? "" : " (읽기 전용)"}</label>
          <textarea
            id="draft-wikitext"
            value={workspace.editorText}
            onChange={(event) => workspace.setEditorText(event.target.value)}
            readOnly={!workspace.editable || workspace.busy}
            rows={28}
            spellCheck={false}
            aria-label="비공개 초안 전체 위키텍스트"
          ></textarea>
        </div>
        <div className="preview-pane">
          <div className="preview-status" aria-live="polite">
            {workspace.renderBusy
              ? "위키 미리보기 생성 중…"
              : workspace.previewCurrent
                ? workspace.dirty ? "수정 내용 미리보기 / 미저장" : "저장된 초안 미리보기"
                : "미리보기 갱신이 필요합니다"}
          </div>
          {workspace.rendered ? (
            <iframe
              title="SFFWiki 비공개 초안 미리보기"
              srcDoc={workspace.rendered}
              sandbox="allow-popups allow-popups-to-escape-sandbox"
              referrerPolicy="no-referrer"
            ></iframe>
          ) : (
            <div className="preview-empty">
              {workspace.renderBusy ? "위키의 인포박스, 이미지, 각주를 불러오고 있습니다." : "미리보기 갱신을 눌러 위키 화면을 확인하세요."}
            </div>
          )}
          <p className="preview-note">미리보기에서는 위키의 스크립트 기능을 실행하지 않습니다. 링크는 새 탭에서 열립니다.</p>
        </div>
      </div>
    </section>
  );
}

function DraftDetail({ workspace }) {
  const { draft, readiness } = workspace;

  return (
    <>
      <DraftSummary workspace={workspace} />
      {!draft.native_draft ? (
        <ReviewWorkspace workspace={workspace} />
      ) : (
        <section>
          <h2>공용 초안 검토</h2>
          <p>
            <a href={draft.native_draft.url} target="_blank" rel="noreferrer">MediaWiki에서 초안과 변경 이력을 확인하세요.</a> 게시 실행은 MCP에서 검증한 revision을 사용합니다.
          </p>
          <button
            className="secondary-action"
            disabled={workspace.busy || draft.status === "published"}
            onClick={workspace.revalidate}
          >
            최신 초안 revision 재검증
          </button>
        </section>
      )}
      <section>
        <h2>검증 기록</h2>
        <p>기존 검증, 승인 기록은 보존합니다. 공용 초안의 편집 이력은 위키에서 확인할 수 있습니다.</p>
        <ul>
          {draft.versions.map((version) => (
            <li key={version.draft_id}>
              <button
                className="secondary-action"
                disabled={workspace.busy || workspace.dirty || version.draft_id === draft.draft_id}
                onClick={() => workspace.load(version.draft_id)}
              >
                {version.draft_id}
              </button>
              {" / "}{version.status} / 정책 {version.policy_version} / {workspace.formatDate(version.updated_at)}
              {version.parent_draft_id ? ` / 이전 ${version.parent_draft_id}` : " / 최초 버전"}
            </li>
          ))}
        </ul>
      </section>
      {!draft.native_draft ? (
        <section>
          <h2>현재 위키와 Diff</h2>
          {!workspace.previewCurrent && workspace.dirty ? <p>마지막 미리보기 기준입니다. 수정 후 미리보기를 갱신하세요.</p> : null}
          <pre>{workspace.preview?.diff || "차이가 없거나 Diff를 조회하지 못했습니다."}</pre>
        </section>
      ) : null}
      <details>
        <summary>검증, Record, 출처 정보</summary>
        <pre>
          {JSON.stringify(
            { validation: draft.validation, readiness, record: draft.product_record, sources: draft.sources, completion: draft.completion },
            null,
            2
          )}
        </pre>
      </details>
    </>
  );
}

export default function McpDraftsPage() {
  const [workspace] = useState(() =>
    createDraftWorkspace({
      api,
      appUrl,
      getOwner: () => session.user?.username,
      initialDraftId: new URLSearchParams(window.location.search).get("draft_id") || "",
      replaceUrl: (url) => history.replaceState(history.state, "", url)
    })
  );
  useStore(workspace);
  useStore(sessionStore);

  const [categories, setCategories] = useState([]);
  const [categoryError, setCategoryError] = useState("");
  const [leaving, setLeaving] = useState(false);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const leaveResolver = useRef(null);

  async function loadCategories() {
    try {
      setCategories((await api.get("/mcp-drafts/metadata")).categories);
      setCategoryError("");
    } catch {
      setCategoryError("부품 목록을 불러오지 못했습니다. 다시 시도하세요.");
    }
  }

  async function resolveLeave(action) {
    if (leaveBusy || !leaveResolver.current) return;
    setLeaveBusy(true);
    if (action === "save") {
      await workspace.saveEdits();
      if (workspace.dirty) {
        setLeaveBusy(false);
        return;
      }
    }
    const resolve = leaveResolver.current;
    leaveResolver.current = null;
    setLeaving(false);
    setLeaveBusy(false);
    resolve(action !== "stay");
  }

  useEffect(() => {
    const removeGuard = registerNavigationGuard(
      () =>
        !workspace.dirty ||
        new Promise((resolve) => {
          leaveResolver.current = resolve;
          setLeaving(true);
        })
    );
    // 응답을 받은 뒤의 상태 변경이므로 연쇄 렌더링을 만들지 않는다.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadCategories();
    workspace.loadList();
    if (workspace.draftId) workspace.load();
    const protectEdits = (event) => {
      if (workspace.dirty) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", protectEdits);
    return () => {
      removeGuard();
      leaveResolver.current?.(false);
      window.removeEventListener("beforeunload", protectEdits);
      workspace.dispose();
    };
    // 화면을 열 때 한 번만 준비한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      {leaving ? <LeaveDialog workspace={workspace} busy={leaveBusy} onResolve={resolveLeave} /> : null}
      <div className="mcp-drafts">
        {categoryError ? (
          <p role="alert">{categoryError} <button onClick={loadCategories}>다시 시도</button></p>
        ) : null}
        <p>연결 계정: {session.user?.username} / 기존 비공개 초안과 공용 위키 초안의 검증 기록입니다.</p>
        <p>기존 작성 폼의 임시저장과 별개인 MCP 문서 초안입니다. 검토 완료는 공개 게시 완료가 아닙니다.</p>
        <DraftList workspace={workspace} categories={categories} />
        <form
          className="lookup"
          onSubmit={(event) => {
            event.preventDefault();
            workspace.load();
          }}
        >
          <label htmlFor="mcp-draft-id">Draft ID</label>
          <input
            id="mcp-draft-id"
            value={workspace.draftId}
            onChange={(event) => workspace.setDraftId(event.target.value)}
            required
            placeholder="drf_…"
          />
          <button disabled={workspace.busy || workspace.dirty}>초안 불러오기</button>
        </form>
        {workspace.failure ? <div className="notice error" role="alert">{workspace.failure}</div> : null}
        {workspace.notice ? <div className="notice info" role="status">{workspace.notice}</div> : null}
        {workspace.busy ? <p role="status">처리 중...</p> : null}
        {workspace.draft ? <DraftDetail workspace={workspace} /> : null}
      </div>
    </>
  );
}
