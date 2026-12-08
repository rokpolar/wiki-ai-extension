import collections
import concurrent.futures
import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path('/Users/rokpolar/wiki-ai-extension')
OUT = Path(__file__).resolve().parent
INDEX = ROOT / 'outputs/rag/index.sqlite'
URL = 'http://127.0.0.1:8776'

def read(name):
    return json.loads((OUT / name).read_text())

def write(name, obj):
    with (OUT / name).open('x') as fd:
        fd.write(json.dumps(obj, ensure_ascii=False, indent=2) + '\n')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def fingerprint():
    package = ROOT / 'backend/sffwiki_rag'
    paths = sorted(p for p in package.rglob('*') if p.suffix in ('.py','.html','.css','.mjs','.js') and p.is_file())
    paths.extend([INDEX, ROOT / 'outputs/rag/provider.env', ROOT / 'backend/requirements.txt'])
    return {'files': {str(p.relative_to(ROOT)): sha(p) for p in paths}, 'cases': sha(OUT/'cases.json'), 'harness': sha(Path(__file__))}

def service(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=75) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)

def run_case(case):
    id = case['id']
    start = time.monotonic()
    try:
        code, response = service('/v1/queries', {'question': case['question']})
        row = {'id': id, 'http_status': code, 'response': response}
    except (OSError, ValueError) as exc:
        row = {'id': id, 'transport_error': type(exc).__name__}
    row['wall_seconds'] = round(time.monotonic() - start, 3)
    write(f'response-{id:02}.json', row)
    print(id, row.get('http_status'), (row.get('response') or {}).get('generation'), row['wall_seconds'], flush=True)
    return row

def normalized(text):
    return re.sub(r'[\W_]+', '', text.casefold())

def questions_in(value):
    if isinstance(value, list):
        for item in value:
            yield from questions_in(item)
    elif isinstance(value, dict):
        for k,v in value.items():
            if k in {'question','previous_question','query','prompt'} and isinstance(v,str):
                yield v
            yield from questions_in(v)

def db():
    conn = sqlite3.connect(INDEX.as_uri() + '?mode=ro',uri=True)
    conn.row_factory = sqlite3.Row
    return conn

def main():
    action = sys.argv[1]
    if action == 'seal':
        with db() as conn:
            rows = []
            for i, line in enumerate((OUT/'cases.tsv').read_text().splitlines(),1):
                ids, question, expected = line.split('\t')
                evidence = []
                for id in map(int, ids.split(',')):
                    evidence.append(dict(conn.execute('select id,title,revision,locator,body from evidence where id=?',(id,)).fetchone()))
                rows.append({'id': i,'question': question,'expected': expected,'evidence': evidence})
            version = conn.execute('select version from manifest').fetchone()[0]
        prior = set()
        prior_files = 0
        for path in sorted((ROOT/'docs/rag').rglob('*.json')):
            prior.update(map(normalized,questions_in(json.loads(path.read_text()))))
            prior_files += 1
        prior.update(map(normalized,(ROOT/'docs/rag/eval20/questions.txt').read_text().splitlines()))
        questions = {normalized(row['question']) for row in rows}
        assert len(rows) == len(questions) == 20 and not questions & prior
        write('cases.json', rows)
        write('seal.json', {'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                            'version': version, 'prior_json_files': prior_files, 'exact_normalized_overlap': 0,
                            'prior_normalized_questions': len(prior),
                            'fingerprint': fingerprint()})
        return
    assert action == 'run'
    seal = read('seal.json')
    assert seal['fingerprint'] == fingerprint()
    code, ready = service('/health')
    assert code == 200 and ready['source_mode'] == 'frozen_snapshot' and ready['index_version'] == seal['version'], ready
    write('start.json', {'ready': ready, 'time': datetime.datetime.now(datetime.timezone.utc).isoformat()})
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run_case, read('cases.json')))
    write('responses.json',results)
    final = fingerprint()
    assert seal['fingerprint'] == final
    write('verification.json',{'finished_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                               'fingerprint_unchanged': True, 'fingerprint': final})

if __name__ == '__main__':
    main()
