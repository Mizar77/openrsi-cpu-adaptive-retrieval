"""Container-side developer study. Only projected corpus and fit/dev data mounted."""
import argparse
import copy
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,'/opt/task')
import numpy as np
from engine import Engine,ndcg,STEM
from policy import read_policy,validate
from judge import measure,fingerprint
import bm25s
from collections import Counter


def read_items(path):
    with path.open() as f:return [json.loads(line) for line in f]


def throttle():
    p=Path('/sys/fs/cgroup/cpu.stat')
    return dict((k,int(v)) for k,v in (line.split() for line in p.read_text().splitlines())) if p.exists() else {}


def compact(stats):return {k:v for k,v in stats.items() if k not in ['rankings','timings_ms']}


def nqc(engine,items):
    from engine import topk
    result=[]
    for item in items:
        ts=bm25s.tokenize([item['text']],stemmer=STEM,return_ids=False,show_progress=False)[0]
        weights=Counter(engine.vocab[t] for t in ts if t in engine.vocab)
        scores=engine._score('bm25',weights,engine.idmap.get(item['_id'],-1))
        result.append(engine._features(ts,weights,scores,topk(scores))['nqc'])
    return float(np.median(result))


def action(docs=0,terms=0,weight=0,ranker='bm25'):
    return {'ranker':ranker,'feedback_documents':docs,'feedback_terms':terms,'feedback_weight':weight,
            'softmax_temperature':1.,'max_document_frequency_fraction':.2,'minimum_document_frequency':2}


def menu(reference,domain,threshold):
    entries=[('identity',action())]
    for docs,terms,weight in [(3,8,.2),(3,8,.4),(10,16,.2),(10,16,.4),(10,32,.2),(20,64,.2),(20,64,.6)]:
        entries.append((f'prf_d{docs}_t{terms}_w{weight}',action(docs,terms,weight)))
    if domain=='scidocs':
        for w in [1,2,4]:entries.append((f'field{w}',action(ranker=f'bm25f_title{w}')))
        entries.append(('field4_prf_d10_t16',action(10,16,.2,'bm25f_title4')))
    policies=[]
    for name,a in entries:
        p=copy.deepcopy(reference);p['domains'][domain]={'root':{'action':0},'actions':[a]};validate(p)
        policies.append((name,p))
    for name,feature,t,left in [('gate_short','query_terms',6.,True),('gate_low_nqc','nqc',threshold,True),('gate_high_nqc','nqc',threshold,False)]:
        p=copy.deepcopy(reference)
        p['domains'][domain]={'root':{'feature':feature,'threshold':t,'left':{'action':1 if left else 0},'right':{'action':0 if left else 1}},'actions':[action(),action(3,8,.2)]}
        validate(p);policies.append((name,p))
    return policies


def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['budget','noise']);parser.add_argument('--round',type=int,default=0)
    a=parser.parse_args();root=Path('/data');out=Path('/output')
    machine=fingerprint();engines={d:Engine(root/d/'corpus.jsonl',d) for d in ['fiqa','scidocs']}
    fit={d:read_items(root/d/'fit.queries.jsonl')[:200] for d in engines}
    reference=read_policy('/opt/task/reference-policy.json')
    report={'mode':a.mode,'round':a.round,'machine':machine,'domains':{}}
    if a.mode=='noise':
        for d,e in engines.items():
            blocks=[]
            for i in range(3):
                before=throttle();cpu=time.process_time();wall=time.perf_counter()
                s=measure(e,fit[d],reference,5,fit[d])
                elapsed=time.perf_counter()-wall;cpu=time.process_time()-cpu;after=throttle()
                blocks.append({**compact(s),'cpu_seconds':cpu,'wall_seconds':elapsed,
                               'cgroup_delta':{k:after[k]-before.get(k,0) for k in after}})
            report['domains'][d]={'blocks':blocks}
        (out/f'noise-{a.round:02d}.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps({'noise_round':a.round,'reference_ms':{d:[x['median_pass_p95_ms'] for x in v['blocks']] for d,v in report['domains'].items()}}),flush=True)
        return
    for d,e in engines.items():
        items=read_items(root/d/'dev.queries.jsonl');labels=json.loads((root/d/'dev.qrels.json').read_text())
        threshold=nqc(e,fit[d]);cal=measure(e,fit[d],reference,5,fit[d]);base=cal['median_pass_p95_ms']
        policies=menu(reference,d,threshold);results=[]
        for i in np.random.default_rng(20261203).permutation(len(policies)):
            name,p=policies[int(i)]
            before=measure(e,fit[d],reference,5,fit[d])
            measured=measure(e,items,p,3,fit[d])
            after=measure(e,fit[d],reference,5,fit[d])
            quality=float(np.mean([ndcg(e,rank,labels[q],q) for q,rank in measured['rankings'].items()]))
            b=before['median_pass_p95_ms'];z=after['median_pass_p95_ms'];lat=measured['median_pass_p95_ms']
            r={'name':name,'policy':p,'ndcg10':quality,'candidate':compact(measured),'before_ms':b,'after_ms':z,
               'cost_ratio_frozen':lat/base,'cost_ratio_local':lat/np.sqrt(b*z),
               'original_guard_passed':bool(all(1/1.15<=v/base<=1.15 for v in [b,z])),
               'feasible':{str(m):bool(lat<=m*base) for m in [2,4,8]}}
            results.append(r)
            report['domains'][d]={'calibration':compact(cal),'fit_queries':len(fit[d]),'dev_queries':len(items),'fit_nqc_median':threshold,'results':results}
            (out/'budget.json').write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps({'domain':d,'policy':name,'ndcg10':quality,'cost_ratio':r['cost_ratio_frozen'],'original_health':r['original_guard_passed']}),flush=True)
    (out/'budget.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
