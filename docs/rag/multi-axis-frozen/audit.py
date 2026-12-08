import json
import re
import statistics
from collections import Counter
from pathlib import Path
import sqlite3

out = Path(__file__).resolve().parent
def load(name):
    return json.loads((out / name).read_text())
root = Path('/Users/rokpolar/wiki-ai-extension')
index = root / 'outputs/rag/index.sqlite'
db = sqlite3.connect(index.as_uri() + '?mode=ro', uri=True)
db.row_factory = sqlite3.Row
from_index = {r['id']: dict(r) for r in db.execute(
    'select id,revision,title,locator,body as text from evidence'
)}

model = Counter()
stages = Counter()
generations = Counter()
statuses = Counter()
codes = Counter()
tokens = 0
citation_errors = []
cases = []
references = []
for expected, row in zip(load('cases.json'), load('responses.json'), strict=True):
    id = expected['id']
    assert row['id'] == id
    codes[row.get('http_status')] += 1
    ans = row.get('response') or {}
    version = ans.get('index_version')
    if version:
        assert version == load('seal.json')['version']
    references.append({r['revision'] for r in expected['evidence']})
    statuses[ans.get('status','unavailable')] += 1
    generations[ans.get('generation','unavailable')] += 1
    inline = {int(n) for n in re.findall(r'\[(\d+)\]', ans.get('answer',''))}
    attached = []
    for c in ans.get('evidence', []):
        attached.append(c['id'])
        src = from_index[c['id']]
        if any(c.get(k) != v for k,v in src.items()):
            citation_errors.append({'case': id, 'id': c['id']})
    if not inline <= set(attached):
        citation_errors.append({'case': id, 'unattached_inline_ids': sorted(inline-set(attached))})
    trace = ans.get('trace', [])
    queries = [e['ids'] for e in trace if e['action'] in ('search','retrieve_product_details')]
    all_ids = {n for query in queries for n in query}
    first = set(queries[0]) if queries else set()
    revs = lambda ids: sorted({from_index[n]['revision'] for n in ids})
    missing = lambda ids: sorted(references[-1] - set(revs(ids)))
    usage = [e for e in trace if e['action'] == 'model_call']
    for call in usage:
        model[call.get('served_model','unreported')] += 1
        stages[call['stage']] += 1
        tokens += (call.get('tokens') or {}).get('total_tokens') or 0
    cases.append({'id': id, 'generation': ans.get('generation'), 'status': ans.get('status'),
                  'answer': ans.get('answer',''), 'wall_seconds': row['wall_seconds'],
                  'initial_search_missing_revisions': missing(first),
                  'all_search_missing_revisions': missing(all_ids),
                  'initial_missing_reference_ids': sorted({r['id'] for r in expected['evidence']} - first),
                  'all_search_missing_reference_ids': sorted({r['id'] for r in expected['evidence']} - all_ids),
                  'missing_cited_revisions': missing(inline),
                  'attached_count': len(attached), 'inline_count': len(inline),
                  'inline_ids': sorted(inline), 'model_calls': len(usage),
                  'checks': [e['checks'] for e in trace if e['action']=='evaluate_constraints'],
                  'reviews': [e for e in trace if e['action']=='verify_answer'],
                  'retries': [e for e in trace if e['action'] in ('retry_answer','retrieve_product_details','generation_rejected')]})
summary = {'count': len(cases), 'http_status': codes, 'api_status': statuses,
           'generation': generations, 'served_models': model, 'model_stages': stages,
           'model_tokens': tokens, 'median_seconds': statistics.median(r['wall_seconds'] for r in cases),
           'citations': sum(r['attached_count'] for r in cases), 'citation_errors': citation_errors,
           'all_revisions_initial': sum(not r['initial_search_missing_revisions'] for r in cases),
           'all_revisions_union': sum(not r['all_search_missing_revisions'] for r in cases),
           'all_revisions_inline': sum(not r['missing_cited_revisions'] for r in cases)}
with (out/'audit.json').open('x') as f:
    f.write(json.dumps({'summary': summary, 'cases': cases},ensure_ascii=False,indent=2) + '\n')
print(json.dumps(summary, ensure_ascii=False, indent=2))
