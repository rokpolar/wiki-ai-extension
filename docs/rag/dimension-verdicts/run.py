import concurrent.futures
import hashlib
import importlib.util
import json
from pathlib import Path

out = Path(__file__).resolve().parent
root = Path('/Users/rokpolar/wiki-ai-extension')
baseline = root / 'docs/rag/multi-axis-frozen'
spec = importlib.util.spec_from_file_location('frozen_replay', baseline/'replay.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
runner.OUT = out
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
def fingerprint():
    package = root / 'backend/sffwiki_rag'
    tracked = [p for p in package.rglob('*') if p.suffix in ('.py','.html','.js','.mjs','.css')]
    return {'code': {str(p.relative_to(package)): sha(p) for p in sorted(tracked)},
            'frozen_cases': sha(baseline/'cases.json'), 'controls': sha(out/'controls.json'),
            'index': sha(root/'outputs/rag/index.sqlite')}
seal = json.loads((baseline/'seal.json').read_text())
data = json.loads((baseline/'cases.json').read_text()) + json.loads((out/'controls.json').read_text())
code, health = runner.service('/health')
assert code == 200 and health['index_version'] == seal['version']
before = fingerprint()
runner.write('manifest.json', {'health': health, **before})
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    rows = list(pool.map(runner.run_case, data))
assert before == fingerprint()
runner.write('responses.json',rows)
