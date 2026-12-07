import sys,json
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, '/tests/runtime')
from judge import evaluate, public_feedback
log=Path('/logs/verifier')
# Integration-fixture-only sentinel; never shipped in the research adapter.
forced=Path('/workspace/smoke-infrastructure-only').exists()
args=SimpleNamespace(public=Path('/opt/corpus'),private=Path('/tests/authority'),
    audit=log/'audit',policy=Path('/workspace/policy.json'))
result=evaluate(args)
if forced: result=public_feedback({}, {}, 'infrastructure_unstable')
print(json.dumps(result))
if result['status']=='scored':
 (log/'reward.json').write_text(json.dumps({'reward':result['score']}))
