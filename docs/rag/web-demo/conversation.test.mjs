import assert from 'node:assert/strict';
import test from 'node:test';
import {Conversation} from '../../../backend/sffwiki_rag/web/conversation.mjs';

const sessionId = '8c23e97f-6fc8-43a8-bf04-a45a840045c0';
const firstTurn = 'b8acdde3-93ce-4f8e-a135-dc8394f6195d';
const secondTurn = '749381eb-2243-4ac9-b78c-678860ce13b0';
const identity = {session_id: sessionId, access_token: 'X'.repeat(43)};
const result = (turn, base = null) => ({
  session_id: sessionId, turn_id: turn, base_turn_id: base, answer: '테스트', evidence: [],
});
const ok = data => ({ok: true, json: async () => data});
const failure = (code, detail = code) => ({ok: false, json: async () => ({code, detail})});

function fixture(...steps) {
  const calls = [];
  let key = 0;
  const conversation = new Conversation(async (url, options) => {
    calls.push({url, ...options});
    const next = steps.shift();
    assert.ok(next, 'unexpected browser request');
    return typeof next === 'function' ? next() : next;
  }, () => String(++key));
  return {calls, conversation};
}

test('creates a session on demand and forwards only its confirmed turn ID', async () => {
  const {calls, conversation} = fixture(ok(identity), ok(result(firstTurn)), ok(result(secondTurn, firstTurn)));
  await conversation.ask('첫 질문');
  await conversation.ask('후속 질문');
  assert.deepEqual(calls.map(c => c.url), ['/v1/sessions', '/v1/queries', '/v1/queries']);
  assert.deepEqual(JSON.parse(calls[2].body), {
    question: '후속 질문', session_id: sessionId, base_turn_id: firstTurn,
  });
  assert.equal(calls[2].headers.Authorization, 'Bearer ' + identity.access_token);
  assert.notEqual(calls[1].headers['Idempotency-Key'], calls[2].headers['Idempotency-Key']);
  assert.equal(conversation.head, secondTurn);
});

test('retries the exact request after loss and advances the head only on success', async () => {
  const {calls, conversation} = fixture(ok(identity), () => { throw new TypeError('offline'); }, ok(result(firstTurn)));
  await assert.rejects(conversation.ask('첫 질문'), {code: 'connection'});
  assert.equal(conversation.head, null);
  await conversation.ask('새 문구로 바꾸려는 시도');
  assert.deepEqual(calls[1], calls[2]);
  assert.equal(conversation.head, firstTurn);
  assert.equal(conversation.previous, '첫 질문');
});

test('pending duplicate can be retried after a conflict response', async () => {
  const {calls, conversation} = fixture(ok(identity), failure('session_in_progress'), ok(result(firstTurn)));
  await assert.rejects(conversation.ask('첫 질문'), {code: 'session_in_progress'});
  await conversation.ask();
  assert.deepEqual(calls[1], calls[2]);
});

for (const code of ['session_expired', 'session_head_conflict', 'session_source_changed']) {
  test(code + ' requires a new conversation without resubmitting automatically', async () => {
    const {calls, conversation} = fixture(ok(identity), failure(code), ok(identity), ok(result(firstTurn)));
    await assert.rejects(conversation.ask('첫 질문'), {code});
    assert.equal(await conversation.ask('같은 질문'), null);
    assert.equal(calls.length, 2);
    assert.equal(conversation.reset(), true);
    await conversation.ask('새 질문');
    assert.equal(calls[2].url, '/v1/sessions');
    assert.equal(JSON.parse(calls[3].body).base_turn_id, null);
  });
}

test('optional legacy mode does not transmit a browser-built conversation', async () => {
  const {calls, conversation} = fixture(failure('sessions_disabled'), ok(result(firstTurn)));
  await conversation.ask('독립 질문');
  assert.deepEqual(JSON.parse(calls[1].body), {question: '독립 질문'});
  assert.deepEqual(calls[1].headers, {'Content-Type': 'application/json'});
  assert.equal(conversation.single, true);
  assert.equal(conversation.previous, null);
});


test('default fetch runs on the browser global instead of the state instance', async (t) => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', function (url) {
    assert.equal(this, globalThis);
    calls.push(url);
    return Promise.resolve(ok(url === '/v1/sessions' ? identity : result(firstTurn)));
  });
  const conversation = new Conversation(undefined, () => 'key');
  await conversation.ask('질문');
  assert.deepEqual(calls, ['/v1/sessions', '/v1/queries']);
});
