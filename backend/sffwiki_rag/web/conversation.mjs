// Keep capabilities, unanswered input and request keys in this page's memory.
export class RequestFailure extends Error {
  constructor(message, code) {
    super(message);
    this.code = code;
  }
}

const requiresNewConversation = new Set([
  'session_expired', 'session_not_found', 'session_token_required', 'session_turn_limit',
  'session_head_conflict', 'session_source_changed', 'idempotency_conflict',
]);
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export class Conversation {
  constructor(fetcher = (...args) => globalThis.fetch(...args), makeKey = () => crypto.randomUUID()) {
    this.fetcher = fetcher;
    this.makeKey = makeKey;
    this.reset();
  }

  reset() {
    if (this.busy) return false;
    this.session = null;
    this.head = null;
    this.previous = null;
    this.pending = null;
    this.blocked = false;
    this.single = false;
    return true;
  }

  async request(url, body, headers = {}) {
    let response;
    let data;
    try {
      response = await this.fetcher(url, {
        method: 'POST',
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        headers: {...headers, ...(body ? {'Content-Type': 'application/json'} : {})},
        body: body ? JSON.stringify(body) : undefined,
      });
      data = await response.json();
    } catch {
      throw new RequestFailure('연결이 끊겼습니다. 같은 질문을 다시 시도해 주세요.', 'connection');
    }
    if (!response.ok) {
      const message = typeof data?.detail === 'string' ? data.detail : '질문을 처리하지 못했습니다.';
      throw new RequestFailure(message, data?.code);
    }
    return data;
  }

  async connect() {
    if (this.session || this.single) return;
    try {
      const session = await this.request('/v1/sessions');
      if (!uuid.test(session?.session_id) || !/^[A-Za-z0-9_-]{43}$/.test(session?.access_token)) {
        throw new RequestFailure('대화 연결을 확인하지 못했습니다.', 'invalid_response');
      }
      this.session = session;
    } catch (error) {
      if (error.code !== 'sessions_disabled') throw error;
      this.single = true;
    }
  }

  async ask(question) {
    if (this.busy || this.blocked) return null;
    // Reuse the original question, base turn and key after an uncertain result.
    this.pending ??= {question, base: this.head, key: this.makeKey()};
    this.busy = true;
    const pending = this.pending;
    try {
      await this.connect();
      const body = {question: pending.question};
      const headers = {};
      if (this.session) {
        body.session_id = this.session.session_id;
        body.base_turn_id = pending.base;
        headers.Authorization = 'Bearer ' + this.session.access_token;
        headers['Idempotency-Key'] = pending.key;
      }
      const data = await this.request('/v1/queries', body, headers);
      if (typeof data?.answer !== 'string' || !Array.isArray(data.evidence) ||
          (this.session && (!uuid.test(data.turn_id) ||
            data.session_id !== this.session.session_id || data.base_turn_id !== pending.base))) {
        throw new RequestFailure('받은 답변을 확인하지 못했습니다. 다시 시도해 주세요.', 'invalid_response');
      }
      this.head = this.session ? data.turn_id : null;
      this.previous = this.session ? pending.question : null;
      this.pending = null;
      return {question: pending.question, data};
    } catch (error) {
      this.blocked = requiresNewConversation.has(error.code);
      if (this.single || this.blocked) this.pending = null;
      throw error;
    } finally {
      this.busy = false;
    }
  }
}
