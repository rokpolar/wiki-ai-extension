import json,sqlite3
from pathlib import Path
from collections import Counter
r=json.loads(Path('replay65.json').read_text())
c=sqlite3.connect('file:/Users/rokpolar/wiki-ai-extension/outputs/rag/index.sqlite?mode=ro',uri=True)
n=0
for x in r:
 o=x.get('output')
 if not o:print(x);continue
 for e in o['evidence']:
  assert c.execute('select title,revision,locator,body from evidence where id=?',(e['id'],)).fetchone()==tuple(e[k] for k in ['title','revision','locator','text'])
  n+=1
 for step in o['trace']:
  if step['action']=='evaluate_constraints':
   for check in step['checks']:
    assert check['margin']==round(check['limit']-check['actual'],6)
    assert check['satisfied']==(check['margin']>=0)
print(len(r),'responses',n,'evidence rows')
for group in ['holdout','original','extra','boundaries','units']:
 print(group,Counter(x['output']['status'] for x in r if x['set']==group))
 for x in r:
  if x['set']==group:print(x['id'],x['output']['generation'],x['output']['answer'][:500])
