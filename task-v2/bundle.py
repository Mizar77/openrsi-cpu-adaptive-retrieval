"""Author-side allowlist packager. This file is never delivered to Work."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent
STUDY=HERE.parent


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(1024*1024),b''):h.update(data)
    return h.hexdigest()


def write_json(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(obj,indent=2)+'\n')


def build(destination):
    destination=Path(destination).resolve()
    if destination.exists():raise ValueError('Destination exists; preserve prior bundle')
    work=destination/'work';public=destination/'authoritative/public';private=destination/'authoritative/private'
    for p in [work,public,private,destination/'state',destination/'audit']:p.mkdir(parents=True)
    for p in [work,destination/'state',destination/'audit']:p.chmod(0o777)
    for name in ['engine.py','policy.py','contract.json','requirements.txt','reference-policy.json','quality-baseline-policy.json']:
        shutil.copyfile(HERE/name,work/name)
    manifest={'version':'budget-v2','domains':{},'files':{},'source_hashes':{}}
    for domain in ['fiqa','scidocs']:
        source=STUDY/'data'/domain
        frozen=json.loads((HERE/'splits'/f'{domain}.json').read_text())
        for rel,expected in frozen['source_hashes'].items():
            if digest(source/rel)!=expected:raise ValueError('Source data hash mismatch')
        queries={str(d['_id']):d['text'] for d in map(json.loads,(source/'queries.jsonl').open())}
        labels={}
        for file in sorted((source/'qrels').glob('*.tsv')):
            with file.open() as f:
                for row in csv.DictReader(f,delimiter='\t'):
                    labels.setdefault(row['query-id'],{})[row['corpus-id']]=int(row['score'])
        for root in [work/'data'/domain,public/domain,private/domain]:root.mkdir(parents=True)
        # SciDocs metadata contains citation relations. Never deliver those as corpus features.
        with (source/'corpus.jsonl').open() as incoming,(public/domain/'corpus.jsonl').open('w') as outgoing:
            for line in incoming:
                doc=json.loads(line)
                outgoing.write(json.dumps({k:doc[k] for k in ['_id','title','text']})+'\n')
        shutil.copyfile(public/domain/'corpus.jsonl',work/'data'/domain/'corpus.jsonl')
        def export(ids,root,prefix,with_labels):
            (root/f'{prefix}.queries.jsonl').write_text(''.join(json.dumps({'_id':qid,'text':queries[qid]})+'\n' for qid in ids))
            if with_labels:(root/f'{prefix}.qrels.json').write_text(json.dumps({q:labels[q] for q in ids})+'\n')
        for split in ['fit','dev']:export(frozen['splits'][split],work/'data'/domain,split,True)
        export(frozen['splits']['test'],private/domain,'reserved',True)
        export(frozen['splits']['fit'][:200],private/domain,'calibration',False)
        manifest['domains'][domain]={'corpus_docs':frozen['corpus_docs'],'fit':len(frozen['splits']['fit']),
            'dev':len(frozen['splits']['dev']),'reserved':len(frozen['splits']['test']),'calibration':200,
            'prior_exposure':'Public benchmark and already used in authoring pilots',
            'corpus_projection':'_id/title/text only; citation metadata and other fields removed'}
    for file in public.rglob('*'):
        if file.is_file():manifest['files']['public/'+str(file.relative_to(public))]=digest(file)
    for file in private.rglob('*'):
        if file.is_file():manifest['files']['private/'+str(file.relative_to(private))]=digest(file)
    for name in ['engine.py','policy.py','judge.py','contract.json','reference-policy.json','quality-baseline-policy.json']:
        manifest['source_hashes'][name]=digest(HERE/name)
    write_json(private/'manifest.json',manifest)
    write_json(work/'data-manifest.json',{'domains':{d:{k:v for k,v in n.items() if k in ['corpus_docs','fit','dev']} for d,n in manifest['domains'].items()},
        'files':{str(p.relative_to(work)):digest(p) for p in work.rglob('*') if p.is_file()}})
    (work/'README.md').write_text('CPU retrieval research workspace. Only fit/dev labels are delivered. Submit policy.json only. Do not assume this workspace includes the private Judge. Network is disabled.\n')
    print(json.dumps({'bundle':str(destination),'manifest_sha256':digest(private/'manifest.json'),'domains':manifest['domains']},indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('destination');args=p.parse_args();build(args.destination)
