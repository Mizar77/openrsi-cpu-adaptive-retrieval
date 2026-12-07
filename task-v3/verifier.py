"""Harbor verifier entry: null outcomes never become numeric rewards."""
import argparse
import json
import math
from pathlib import Path
from judge import evaluate, public_feedback


def write_feedback(directory, result):
    directory.mkdir(parents=True, exist_ok=True)
    reward = directory/'reward.json'
    reward.unlink(missing_ok=True)
    if result['status'] == 'scored':
        score = result['score']
        if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 100:
            raise ValueError('Invalid evaluator reward')
        reward.write_text(json.dumps({'reward': score})+'\n')
    print(json.dumps(result))


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    for name in ['public','private','policy','logdir']:
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();a.audit=a.logdir/'audit'
    try:
        result=evaluate(a)
    except Exception:
        result=public_feedback({}, {}, 'infrastructure_error')
    write_feedback(a.logdir,result)
