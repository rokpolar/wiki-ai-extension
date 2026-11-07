import { useEffect, useRef, useState } from "react";

import { api, errorText } from "../lib/api.js";
import { formatTime } from "../lib/format.js";

const PAGE_SIZE = 100;

export default function AdminDashboardPage() {
  const [logs, setLogs] = useState({ items: [], total: 0 });
  const [filters, setFilters] = useState({ username: "", level: "", step: "" });
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const generation = useRef(0);

  async function load(next = 0, query = filters) {
    const ticket = ++generation.current;
    setBusy(true);
    setError("");
    try {
      const result = await api.get("/admin/dashboard/logs", {
        query: { ...query, source: "auto_approval", offset: next, limit: PAGE_SIZE }
      });
      if (ticket === generation.current) {
        setLogs(result);
        setOffset(next);
      }
    } catch (cause) {
      if (ticket === generation.current) setError(errorText(cause));
    } finally {
      if (ticket === generation.current) setBusy(false);
    }
  }

  useEffect(() => {
    const requests = generation;
    // 응답을 받은 뒤의 상태 변경이므로 연쇄 렌더링을 만들지 않는다.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
    return () => {
      requests.current += 1;
    };
    // 화면을 열 때 한 번만 조회한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setFilter = (key) => (event) => setFilters({ ...filters, [key]: event.target.value });

  return (
    <section className="admin-dashboard">
      <h1>신규 가입 자동 승인 로그</h1>
      <p>기존 승인 처리의 읽기 전용 기록입니다. 이 화면에서 승인하거나 재시도하지 않습니다.</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          load();
        }}
      >
        <label>
          계정
          <input value={filters.username} onChange={setFilter("username")} />
        </label>
        <label>
          단계
          <input value={filters.step} onChange={setFilter("step")} />
        </label>
        <label>
          수준
          <select value={filters.level} onChange={setFilter("level")}>
            <option value="">전체</option>
            <option>info</option>
            <option>warning</option>
            <option>error</option>
          </select>
        </label>
        <button disabled={busy}>조회</button>
      </form>
      {error ? (
        <p role="alert" className="notice error">
          {error}
        </p>
      ) : null}
      {busy ? <p role="status">조회 중...</p> : null}
      <div className="log-table">
        <table>
          <thead>
            <tr>
              <th>시각</th>
              <th>계정</th>
              <th>단계</th>
              <th>기록</th>
            </tr>
          </thead>
          <tbody>
            {logs.items.map((item) => (
              <tr key={item.id}>
                <td>{formatTime(item.ts_unix)}</td>
                <td>{item.username || "-"}</td>
                <td>
                  {item.level} · {item.step}
                </td>
                <td>{item.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button disabled={busy || !offset} onClick={() => load(Math.max(0, offset - PAGE_SIZE))}>
        이전
      </button>
      <button disabled={busy || offset + PAGE_SIZE >= logs.total} onClick={() => load(offset + PAGE_SIZE)}>
        다음
      </button>
    </section>
  );
}
