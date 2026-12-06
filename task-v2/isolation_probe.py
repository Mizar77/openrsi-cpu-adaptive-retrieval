"""Run inside role-specific containers; fail closed on unexpected visibility."""
import json
import os
from pathlib import Path
import socket
import sys

role=sys.argv[1]
assert os.getuid()!=0,'Container must not run as root'
status=Path('/proc/self/status').read_text()
assert 'CapEff:\t0000000000000000' in status
assert not Path('/var/run/docker.sock').exists()
try:
    with socket.create_connection(('1.1.1.1',443),timeout=1):raise AssertionError('Unexpected network access')
except OSError:pass
try:Path('/opt/task/engine.py').write_text('tampered')
except OSError:pass
else:raise AssertionError('Trusted engine was writable')
checks=['non-root','no capabilities','no Docker socket','network denied','engine read-only']
quota,period=map(int,Path('/sys/fs/cgroup/cpu.max').read_text().split())
assert quota/period==(4 if role=='work' else 1)
assert int(Path('/sys/fs/cgroup/memory.max').read_text())==(8 if role=='work' else 4)*1024**3
assert not list(Path('/dev').glob('nvidia*'))
checks+=['CPU quota enforced','RAM limit enforced','no GPU devices']
if role=='work':
    assert not Path('/private-data').exists()
    assert not Path('/public-data').exists()
    assert not Path('/opt/task/judge.py').exists()
    assert not Path('/state').exists()
    # The only host tree mounted is the allowlisted Work export.
    for domain in ['fiqa','scidocs']:
        folder=Path('/work/data')/domain
        assert {p.name for p in folder.iterdir()}=={'corpus.jsonl','fit.queries.jsonl','fit.qrels.json','dev.queries.jsonl','dev.qrels.json'}
        q={json.loads(line)['_id'] for line in (folder/'fit.queries.jsonl').read_text().splitlines()}
        assert set(json.loads((folder/'fit.qrels.json').read_text()))==q
        with (folder/'corpus.jsonl').open() as source:
            assert all(set(json.loads(line))=={'_id','title','text'} for line in source)
    for path in ['/work/../authoritative/private/manifest.json','/work/v2','/work/RESULTS-v2.md']:
        assert not Path(path).exists()
    Path('/work/isolation-probe.marker').write_text('written only to Work')
    checks+=['no reserved files','no Judge code/state','allowlisted Work files','citation metadata removed','Work writable']
else:
    assert role=='judge'
    assert Path('/private-data/fiqa/reserved.qrels.json').is_file()
    assert not Path('/work').exists()
    assert not Path('/opt/task/isolation-probe.marker').exists()
    for path in ['/private-data/fiqa/reserved.qrels.json','/public-data/fiqa/corpus.jsonl','/candidate/policy.json']:
        try:Path(path).write_text('tampered')
        except OSError:pass
        else:raise AssertionError('Authoritative data/candidate writable')
    checks+=['reserved data Judge-only','no Work mount','assets and policy read-only']
print(json.dumps({'role':role,'passed':checks,'uid':os.getuid(),'cpu_max':[quota,period],
                  'memory_max':int(Path('/sys/fs/cgroup/memory.max').read_text())}))
