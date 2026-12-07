"""Trusted direct evaluator; public feedback is a separate bounded JSON object."""
import os
for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']:os.environ[k]='1'
import argparse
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
import numpy as np
from engine import Engine,ndcg
from policy import CONTRACT,read_policy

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


CALIBRATION_ENV = "OPENRSI_FROZEN_CALIBRATION_JSON"
PROTOCOL = "harness-native-v3"


def constrain_process():
    if os.environ.get('PYTHONHASHSEED') != '0':
        raise RuntimeError('PYTHONHASHSEED must be fixed to 0 before interpreter startup')
    if sys.platform != 'linux':
        raise RuntimeError('Authoritative calibration/evaluation requires Linux')
    cap = 4 * 1024**3
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    machine = fingerprint()
    machine['pythonhashseed'] = '0'
    return machine


def decode_calibration(raw):
    if not raw or len(raw.encode()) > 16384:
        raise ValueError('Missing or oversized frozen calibration')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate calibration key')
            result[key] = value
        return result
    value = json.loads(raw, object_pairs_hook=unique,
                       parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Nonfinite calibration')))
    if value.get('protocol') != PROTOCOL:
        raise ValueError('Calibration protocol mismatch')
    if set(value.get('domains', {})) != set(DOMAINS):
        raise ValueError('Incomplete calibration')
    import math
    for domain in DOMAINS:
        row = value['domains'][domain]
        for key in ['reference_ms', 'budget_ms', 'health_absolute_margin_ms']:
            if type(row.get(key)) not in (int, float) or not math.isfinite(row[key]) or row[key] < 0:
                raise ValueError('Invalid calibration number')
        reference = row['reference_ms']
        if reference <= 0 or abs(row['budget_ms'] - 4*reference) > 1e-10:
            raise ValueError('Frozen budget mismatch')
        if abs(row['health_absolute_margin_ms'] - min(.10, .10*row['budget_ms'])) > 1e-10:
            raise ValueError('Frozen guard mismatch')
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def calibrate(args):
    machine = constrain_process()
    asset = verify_assets(args.public, args.private)
    reference = read_policy(HERE/'reference-policy.json')
    result = {'protocol': PROTOCOL, 'asset_manifest_sha256': asset,
              'machine': machine, 'domains': {}}
    engines = {d: Engine(args.public/d/'corpus.jsonl', d) for d in DOMAINS}
    for domain in DOMAINS:
        items = queries(args.private/domain/'calibration.queries.jsonl')
        stats = measure(engines[domain], items, reference, 5, items)
        ref = stats['median_pass_p95_ms']; budget = 4*ref
        result['domains'][domain] = {'reference_ms': ref, 'budget_ms': budget,
            'health_absolute_margin_ms': min(.10, .10*budget),
            'pass_p95_ms': stats['pass_p95_ms']}
    # Author/operator only. Exclusive create refuses overwrite; never called by Judge.
    with args.calibration_output.open('x') as handle:
        handle.write(canonical(result)+'\n')
    print(json.dumps({'status': 'calibrated', 'calibration_sha256':
        hashlib.sha256(canonical(result).encode()).hexdigest()}))


def evaluate(args):
    machine = constrain_process()
    calibration = decode_calibration(os.environ.get(CALIBRATION_ENV, ''))
    if calibration['machine'] != machine:
        raise RuntimeError('Calibration worker/runtime mismatch')
    if verify_assets(args.public, args.private) != calibration['asset_manifest_sha256']:
        raise RuntimeError('Frozen authority mismatch')
    proof = {'protocol': PROTOCOL, 'calibration_sha256':
        hashlib.sha256(canonical(calibration).encode()).hexdigest(),
        'authority': 'verifier-only runtime environment', 'persistent_state': False,
        'affinity': machine['affinity'], 'address_space_limit_bytes': resource.getrlimit(resource.RLIMIT_AS)[0]}
    args.audit.mkdir(parents=True, exist_ok=True)
    dump(args.audit/'calibration-proof.json', proof)
    try:
        info = args.policy.lstat()
        if not stat.S_ISREG(info.st_mode): raise ValueError('Nonregular policy')
        candidate = read_policy(args.policy)
    except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,OSError,OverflowError):
        return public_feedback({}, {}, 'candidate_invalid')
    reference = read_policy(HERE/'reference-policy.json')
    engines = {d: Engine(args.public/d/'corpus.jsonl', d) for d in DOMAINS}
    calibrators = {d: queries(args.private/d/'calibration.queries.jsonl') for d in DOMAINS}
    panels = {d: queries(args.private/d/'reserved.queries.jsonl') for d in DOMAINS}
    relevance = {d: json.loads((args.private/d/'reserved.qrels.json').read_text()) for d in DOMAINS}
    result = public_feedback({}, {}, 'infrastructure_unstable')
    # At most one identical-policy retry INSIDE this allocated round; no refund.
    for retry in range(2):
        healthy = True; quality = {}; ratios = {}; audit = {'domains': {}, 'retry': retry}
        for domain in DOMAINS:
            engine = engines[domain]; items = calibrators[domain]; row = calibration['domains'][domain]
            before = measure(engine, items, reference, 5, items)
            healthy &= machine_healthy(before['median_pass_p95_ms'], row['reference_ms'], row['health_absolute_margin_ms'])
            if not healthy: break
            stats = measure(engine, panels[domain], candidate, 3, items)
            after = measure(engine, items, reference, 5, items)
            healthy &= machine_healthy(after['median_pass_p95_ms'], row['reference_ms'], row['health_absolute_margin_ms'])
            quality[domain] = float(np.mean([ndcg(engine, ranks, relevance[domain][qid], qid)
                for qid, ranks in stats['rankings'].items()]))
            ratios[domain] = stats['median_pass_p95_ms']/row['budget_ms']
            audit['domains'][domain] = {'before_ms': before['median_pass_p95_ms'],
                'after_ms': after['median_pass_p95_ms'], 'candidate': stats, 'quality': quality[domain]}
            if not healthy: break
        audit['healthy'] = bool(healthy)
        dump(args.audit/f'retry-{retry}.json', audit)
        if healthy:
            return public_feedback(quality, ratios, None if all(x<=1 for x in ratios.values()) else 'latency_budget')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['calibrate','evaluate'])
    for name in ['public','private','audit']:
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--policy', type=Path)
    parser.add_argument('--calibration-output', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'calibrate':
            if args.calibration_output is None: parser.error('--calibration-output required')
            calibrate(args)
        else:
            if args.policy is None: parser.error('--policy required')
            print(json.dumps(evaluate(args)))
    except Exception:
        # No environment payload or authority traceback is exposed as candidate feedback.
        print(json.dumps(public_feedback({}, {}, 'infrastructure_error')))
        sys.exit(2)
