import {Conversation} from './conversation.mjs';

const area = document.getElementById('question');
const form = document.getElementById('question-form');
const status = document.getElementById('status');
const context = document.getElementById('context');
const result = document.getElementById('result');
const submit = document.getElementById('submit');
const retry = document.getElementById('retry');
const reset = document.getElementById('reset');
const examples = document.getElementById('examples');
const progress = document.getElementById('progress');
const sources = document.getElementById('sources');
const sourceList = document.getElementById('source-list');
const answer = document.getElementById('answer');
const asked = document.getElementById('asked');
const trace = document.getElementById('trace');
const conversation = new Conversation();

function announce(message, error = false) {
  status.textContent = message;
  status.toggleAttribute('data-error', error);
}

function renderControls() {
  const {busy, pending, blocked, previous, single, session} = conversation;
  area.readOnly = busy || Boolean(pending) || blocked;
  examples.disabled = area.readOnly;
  reset.hidden = !(session || pending || blocked || previous);
  reset.disabled = busy;
  submit.hidden = Boolean(pending) && !busy || blocked;
  submit.disabled = busy;
  submit.textContent = previous ? '후속 질문 검색' : '근거 검색';
  retry.hidden = busy || !pending || blocked;
  progress.hidden = !busy;
  if (previous) {
    context.textContent = '직전 질문: ' + previous;
  } else if (single) {
    context.textContent = '이 서버에서는 질문을 각각 검색합니다.';
  } else {
    context.textContent = '첫 질문을 보내면 이 화면에서 후속 질문을 이어갈 수 있습니다.';
  }
}

function renderResult(question, data) {
  asked.textContent = question;
  answer.textContent = data.answer;
  sourceList.replaceChildren();
  for (const source of data.evidence) {
    const listItem = document.createElement('li');
    const details = document.createElement('details');
    const label = document.createElement('summary');
    const text = document.createElement('p');
    text.className = 'source-text';
    label.textContent = '[' + source.id + '] ' + source.title + ' · ' + source.locator;
    text.textContent = source.text;
    details.append(label, text);
    if (Number.isSafeInteger(source.revision) && source.revision > 0) {
      const link = document.createElement('a');
      link.href = 'https://sffwiki.org/index.php?oldid=' + source.revision;
      link.textContent = '위키 판본 ' + source.revision + ' 보기';
      details.append(link);
    }
    listItem.append(details);
    sourceList.append(listItem);
  }
  sources.hidden = !data.evidence.length;
  trace.textContent = JSON.stringify(data.trace ?? [], null, 2);
  result.hidden = false;
  announce({
    answered: '답변을 확인할 수 있습니다.',
    partial: '확인 가능한 조건만 답했습니다.',
    needs_clarification: '추가 정보가 필요합니다.',
    insufficient_evidence: '답변에 필요한 근거를 찾지 못했습니다.',
  }[data.status] ?? '검색이 끝났습니다.');
}

async function search() {
  const question = conversation.pending?.question ?? area.value.trim();
  if (!question || conversation.busy || conversation.blocked) return;
  announce('');
  result.hidden = true;
  const operation = conversation.ask(question);
  renderControls();
  try {
    const response = await operation;
    if (!response) return;
    renderResult(response.question, response.data);
    area.value = '';
  } catch (error) {
    const recovery = conversation.blocked ? ' 새 대화를 열어 질문을 이어갈 수 있습니다.' : '';
    announce(error.message + recovery, true);
  } finally {
    renderControls();
    if (conversation.blocked) reset.focus();
    else if (!retry.hidden) retry.focus();
    else area.focus();
  }
}

form.addEventListener('submit', event => {
  event.preventDefault();
  if (!area.value.trim()) {
    area.setCustomValidity('질문을 입력해 주세요.');
    area.reportValidity();
    return;
  }
  search();
});
area.addEventListener('input', () => area.setCustomValidity(''));
retry.addEventListener('click', search);
reset.addEventListener('click', () => {
  if (!conversation.reset()) return;
  result.hidden = true;
  answer.textContent = asked.textContent = trace.textContent = '';
  sourceList.replaceChildren();
  area.setCustomValidity('');
  announce('새 대화를 시작합니다.');
  renderControls();
  area.focus();
});
for (const button of examples.querySelectorAll('[data-example]')) {
  button.addEventListener('click', () => {
    area.value = button.dataset.example;
    area.setCustomValidity('');
    area.focus();
  });
}
