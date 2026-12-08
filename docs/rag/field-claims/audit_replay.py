import json,sqlite3
from pathlib import Path
from collections import Counter
rows=json.loads(Path('replay50.json').read_text())
db=sqlite3.connect('file:/Users/rokpolar/wiki-ai-extension/outputs/rag/index.sqlite?mode=ro',uri=True)
version=db.execute('select version from manifest').fetchone()[0]
n=0
for x in rows:
 if 'output' not in x:continue
 o=x['output'];assert o['index_version']==version
 for e in o['evidence']:
  assert db.execute('select title,revision,locator,body from evidence where id=?',(e['id'],)).fetchone()==tuple(e[k] for k in ('title','revision','locator','text'))
  n+=1
print('responses',len(rows),'evidence rows',n)
for group in ('holdout','original','extra'):
 s=[x for x in rows if x['set']==group]
 print(group,Counter(x.get('output',{}).get('status','error') for x in s))
 for x in s:print(x['id'],x.get('output',{}).get('answer',x.get('error'))[:450])
