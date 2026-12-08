import hashlib
import json
import re
import sqlite3
import statistics
from collections import Counter
from pathlib import Path

root = Path('/Users/rokpolar/wiki-ai-extension')
out = Path(__file__).resolve().parent
load = lambda name: json.loads((out / name).read_text())
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
manifest = load('manifest.json')
package = root / 'backend/sffwiki_rag'
index = root / 'outputs/rag/index.sqlite'
baseline = root / 'docs/rag/multi-axis-frozen'
assert manifest['index'] == sha(index)
assert manifest['frozen_cases'] == sha(baseline/'cases.json')
assert manifest['controls'] == sha(out/'controls.json')
for path, digest in manifest['code'].items():
    assert sha(package / path) == digest
with sqlite3.connect(index.as_uri() + '?mode=ro', uri=True) as db:
    db.row_factory = sqlite3.Row
    sources = {r['id']:dict(r) for r in db.execute(
        'select id,title,revision,locator,body as text from evidence'
    )}
responses = load('responses.json')
assert [r['id'] for r in responses] == list(range(1, 26))
usage = Counter()
models = Counter()
codes = Counter()
statuses = Counter()
tokens = 0
attached = 0
per_case = []

for row in responses:
    answer = row.get('response') or {}
    assert answer.get('index_version') == manifest['health']['index_version']
    codes[row.get('http_status')] += 1
    statuses[answer.get('status')] += 1
    for item in answer.get('evidence', []):
        assert all(item.get(key) == value for key, value in sources[item['id']].items())
        attached += 1
    inline = {int(n) for n in re.findall(r'\[(\d+)\]', answer.get('answer',''))}
    assert inline <= {r['id'] for r in answer.get('evidence', [])}
    trace = answer['trace']
    for event in trace:
        if event['action'] == 'model_call':
            usage[event['stage']] += 1
            models[event.get('served_model','unreported')] += 1
            tokens += (event.get('tokens') or {}).get('total_tokens', 0)
    verified = [e for e in trace if e['action'] == 'verify_answer']
    calculations = [e for e in trace if e['action'] == 'evaluate_constraints']
    per_case.append({
        'id': row['id'],
        'http': row['http_status'],
        'status': answer['status'],
        'generation': answer['generation'],
        'verdicts': [item['configurations'] for item in calculations],
        'review': [{'supported': e['supported'], 'complete': e['complete'], 'gap': e['gap']} for e in verified],
        'inline_citations': sorted(inline),
    })
summary = {'http': codes, 'statuses': statuses, 'models': models, 'provider_stages': usage,
           'provider_tokens': tokens, 'cited_rows_checked': attached,
           'median_seconds': statistics.median(r['wall_seconds'] for r in responses),
           'max_seconds': max(r['wall_seconds'] for r in responses)}
with (out/'verification.json').open('x') as fd:
    fd.write(json.dumps({'summary':summary,'cases':per_case},ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2))
