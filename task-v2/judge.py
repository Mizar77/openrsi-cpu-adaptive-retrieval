"""Trusted direct evaluator; public feedback is a separate bounded JSON object."""
import os
for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']:os.environ[k]='1'
import argparse
import fcntl
import gc
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import resource
import stat
import sys
import time
import uuid
import numpy as np
from engine import Engine,ndcg
from policy import CONTRACT,read_policy
from contextlib import contextmanager

HERE=Path(__file__).resolve().parent
DOMAINS=['fiqa','scidocs']


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for data in iter(lambda:f.read(1024*1024),b''):h.update(data)
    return h.hexdigest()


def dump(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,indent=2)+'\n');temp.replace(path)


def queries(path):
    with Path(path).open() as handle:return [json.loads(line) for line in handle]


def fingerprint():
    affinity=None
    if hasattr(os,'sched_getaffinity'):
        allowed=os.sched_getaffinity(0);os.sched_setaffinity(0,{min(allowed)})
        affinity=sorted(os.sched_getaffinity(0))
    return {'platform':platform.system(),'arch':platform.machine(),'python':platform.python_version(),
            'affinity':affinity,'packages':{p:importlib.metadata.version(p) for p in ['bm25s','numpy','scipy','PyStemmer']}}


def verify_assets(public,private):
    manifest=json.loads((private/'manifest.json').read_text())
    for relative,expected in manifest['files'].items():
        root,path=relative.split('/',1);actual=(public if root=='public' else private)/path
        if digest(actual)!=expected:raise RuntimeError('Authoritative data integrity failure')
    for filename,expected in manifest['source_hashes'].items():
        if digest(HERE/filename)!=expected:raise RuntimeError('Evaluator source integrity failure')
    return digest(private/'manifest.json')


def measure(engine,items,policy,passes,warmup):
    for item in warmup[:20]:engine.retrieve(item['text'],item['_id'],policy)
    gc.collect()
    all_lat=[];rankings={};pass95=[]
    was_enabled=gc.isenabled();gc.disable()
    try:
        for repeat in range(passes):
            lat=[]
            for i in np.random.default_rng(20261203+repeat).permutation(len(items)):
                item=items[int(i)]
                begin=time.perf_counter_ns()
                ranked=engine.retrieve(item['text'],item['_id'],policy)
                lat.append((time.perf_counter_ns()-begin)/1e6)
                if repeat==0:rankings[item['_id']]=ranked.tolist()
                elif rankings[item['_id']]!=ranked.tolist():raise ValueError('Nondeterministic candidate ranking')
            all_lat.extend(lat);pass95.append(float(np.percentile(lat,95)))
    finally:
        if was_enabled:gc.enable()
    return {'median_pass_p95_ms':float(np.median(pass95)),'pass_p95_ms':pass95,
            'p50_ms':float(np.percentile(all_lat,50)),'p99_ms':float(np.percentile(all_lat,99)),
            'rankings':rankings,'timings_ms':all_lat}


def machine_healthy(observed,reference,absolute_margin=None):
    rule=CONTRACT['latency']
    if absolute_margin is None:
        budget=rule['budget_multiplier']*reference
        absolute_margin=min(rule['health_absolute_margin_ms'],rule['health_absolute_margin_budget_fraction_cap']*budget)
    return abs(observed-reference)<=rule['health_relative_tolerance']*reference+absolute_margin


def public_feedback(quality,ratios,reason=None):
    valid=reason is None
    return {'status':'scored' if valid else 'unscored','reason':reason,
            'score':round(100*sum(quality.values())/2,6) if valid else None,
            'domains':{d:{'ndcg10':round(quality[d],4),'normalized_p95':round(ratios[d],3)} for d in quality}}


@contextmanager
def lock(state):
    state.mkdir(parents=True,exist_ok=True)
    with (state/'worker.lock').open('a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        yield


def calibrate(args):
    path=args.state/'calibration.json'
    with lock(args.state):
        if path.exists():raise RuntimeError('Calibration exists; frozen budget cannot be replaced')
        asset=verify_assets(args.public,args.private);machine=fingerprint()
        reference=read_policy(HERE/'reference-policy.json')
        result={'asset_manifest_sha256':asset,'machine':machine,'domains':{},'created_unix':time.time()}
        # Match the evaluator's resident assets; do not calibrate a smaller process.
        engines={d:Engine(args.public/d/'corpus.jsonl',d) for d in DOMAINS}
        for d in DOMAINS:
            engine=engines[d]
            items=queries(args.private/d/'calibration.queries.jsonl')
            stats=measure(engine,items,reference,5,items)
            reference_ms=stats['median_pass_p95_ms'];budget=CONTRACT['latency']['budget_multiplier']*reference_ms
            result['domains'][d]={'reference_ms':reference_ms,'budget_ms':budget,
                'health_absolute_margin_ms':min(CONTRACT['latency']['health_absolute_margin_ms'],CONTRACT['latency']['health_absolute_margin_budget_fraction_cap']*budget),
                'pass_p95_ms':stats['pass_p95_ms']}
        dump(path,result)
        print(json.dumps({'status':'calibrated','machine':machine,'domains':result['domains']}))


def evaluate(args):
    with lock(args.state):
        calibration=json.loads((args.state/'calibration.json').read_text())
        if fingerprint()!=calibration['machine']:raise RuntimeError('Calibration worker/runtime mismatch')
        if verify_assets(args.public,args.private)!=calibration['asset_manifest_sha256']:raise RuntimeError('Calibration data mismatch')
        ledger_path=args.state/'ledger.json'
        ledger=json.loads(ledger_path.read_text()) if ledger_path.exists() else {'attempts':[]}
        if len(ledger['attempts'])>=20:
            print(json.dumps(public_feedback({}, {},'evaluation_limit')));return
        record={'attempt':len(ledger['attempts'])+1,'id':uuid.uuid4().hex,'started_unix':time.time(),'status':'started'}
        ledger['attempts'].append(record);dump(ledger_path,ledger)
        try:
            info=args.policy.lstat()
            if not stat.S_ISREG(info.st_mode):raise ValueError('Policy must be a regular file, not a symlink')
            candidate=read_policy(args.policy)
            record['policy_canonical_sha256']=hashlib.sha256(json.dumps(candidate,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,OSError,OverflowError):
            record['status']='candidate_invalid';dump(ledger_path,ledger)
            print(json.dumps(public_feedback({}, {},'candidate_invalid')));return
        reference=read_policy(HERE/'reference-policy.json')
        engines={d:Engine(args.public/d/'corpus.jsonl',d) for d in DOMAINS}
        calibrators={d:queries(args.private/d/'calibration.queries.jsonl') for d in DOMAINS}
        panels={d:queries(args.private/d/'reserved.queries.jsonl') for d in DOMAINS}
        relevance={d:json.loads((args.private/d/'reserved.qrels.json').read_text()) for d in DOMAINS}
        last_reason='infrastructure_unstable'
        for retry in range(2):
            audit={'attempt':record['attempt'],'retry':retry,'domains':{},'machine':calibration['machine']}
            healthy=True;quality={};ratios={}
            for d in DOMAINS:
                engine=engines[d];items=calibrators[d];base=calibration['domains'][d]['reference_ms']
                before=measure(engine,items,reference,5,items)
                healthy &= machine_healthy(before['median_pass_p95_ms'],base,calibration['domains'][d]['health_absolute_margin_ms'])
                if not healthy:
                    audit['domains'][d]={'health_before':{k:v for k,v in before.items() if k not in ['rankings','timings_ms']}}
                    break
                candidate_stats=measure(engine,panels[d],candidate,3,items)
                after=measure(engine,items,reference,5,items)
                healthy &= machine_healthy(after['median_pass_p95_ms'],base,calibration['domains'][d]['health_absolute_margin_ms'])
                quality[d]=float(np.mean([ndcg(engine,r,relevance[d][q],q) for q,r in candidate_stats['rankings'].items()]))
                ratios[d]=candidate_stats['median_pass_p95_ms']/calibration['domains'][d]['budget_ms']
                audit['domains'][d]={'health_before_ms':before['median_pass_p95_ms'],'health_after_ms':after['median_pass_p95_ms'],
                    'candidate':candidate_stats,'quality':quality[d],'normalized_p95':ratios[d]}
                if not healthy:break
            peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            audit['peak_rss_bytes']=peak if sys.platform=='darwin' else peak*1024
            audit['healthy']=bool(healthy)
            dump(args.audit/f'{record["id"]}-retry-{retry}.json',audit)
            if healthy:
                last_reason=None if all(r<=1 for r in ratios.values()) else 'latency_budget'
                result=public_feedback(quality,ratios,last_reason)
                break
            result=public_feedback({}, {},'infrastructure_unstable')
        record['status']=result['reason'] or 'scored';record['retries']=retry;record['finished_unix']=time.time()
        if result['reason']=='infrastructure_unstable':
            # No scored candidate was obtained; preserve audit but refund attempt capacity.
            failed=args.state/'infrastructure-attempts.json'
            previous=json.loads(failed.read_text()) if failed.exists() else []
            previous.append(record);dump(failed,previous);ledger['attempts'].pop()
        dump(ledger_path,ledger)
        print(json.dumps(result))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['calibrate','evaluate'])
    p.add_argument('--public',type=Path,required=True);p.add_argument('--private',type=Path,required=True)
    p.add_argument('--state',type=Path,required=True);p.add_argument('--audit',type=Path,required=True)
    p.add_argument('--policy',type=Path);a=p.parse_args()
    try:
        if a.command=='calibrate':calibrate(a)
        elif a.policy is None:p.error('--policy is required')
        else:evaluate(a)
    except Exception as error:
        try:dump(a.audit/f'error-{uuid.uuid4().hex}.json',{'type':type(error).__name__,'message':str(error)})
        except OSError:pass
        print(json.dumps(public_feedback({}, {},'infrastructure_error')))
        sys.exit(2)
