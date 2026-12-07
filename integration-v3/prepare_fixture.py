"""Prepare a dev-only fixture from an existing allowlisted Work data export."""
import argparse,hashlib,json,shutil
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--work-data',type=Path,required=True)
p.add_argument('--output',type=Path,required=True)
p.add_argument('--base-image',default='openrsi-cpu-work:local')
a=p.parse_args();here=Path(__file__).resolve().parent;runtime=here.parent/'task-v3'
assert not a.output.exists(),'Preserve earlier validation directories'
shutil.copytree(here/'fixtures',a.output/'harbor-task')
task=a.output/'harbor-task';env=task/'environment';tests=task/'tests'
f=env/'Dockerfile';f.write_text(f.read_text().replace('FROM openrsi-cpu-work:local','FROM '+a.base_image))
manifest={'version':'harness-native-v3-dev-smoke','files':{},'source_hashes':{}}
for domain in ['fiqa','scidocs']:
 source=a.work_data/domain;public=env/'corpus'/domain;private=tests/'authority'/domain
 public.mkdir(parents=True);private.mkdir(parents=True)
 split=json.loads((runtime/'splits'/f'{domain}.json').read_text())['splits']
 fit=[json.loads(x) for x in (source/'fit.queries.jsonl').read_text().splitlines()]
 dev=[json.loads(x) for x in (source/'dev.queries.jsonl').read_text().splitlines()]
 assert [x['_id'] for x in fit[:200]]==split['fit'][:200]
 assert {x['_id'] for x in dev}==set(split['dev'])
 with (source/'corpus.jsonl').open() as handle:
  for line in handle:assert set(json.loads(line))=={'_id','title','text'}
 shutil.copyfile(source/'corpus.jsonl',public/'corpus.jsonl')
 (private/'calibration.queries.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in fit[:200]))
 shutil.copyfile(source/'dev.queries.jsonl',private/'reserved.queries.jsonl')
 shutil.copyfile(source/'dev.qrels.json',private/'reserved.qrels.json')
for destination in [tests/'runtime',env/'runtime']:
 destination.mkdir()
 for name in ['engine.py','policy.py','judge.py','contract.json','reference-policy.json','quality-baseline-policy.json']:
  shutil.copyfile(runtime/name,destination/name)
for root,kind in [(env/'corpus','public'),(tests/'authority','private')]:
 for f in root.rglob('*'):
  if f.is_file():manifest['files'][kind+'/'+str(f.relative_to(root))]=hashlib.sha256(f.read_bytes()).hexdigest()
for f in (tests/'runtime').iterdir():manifest['source_hashes'][f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
(tests/'authority/manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
(a.output/'operator').mkdir();(a.output/'operator').chmod(0o777)
print('Prepared development-only authorities; fixture reserved.* names hold dev data only.')
