"""Draft policy parser/interpreter only; not a complete retrieval Judge."""
import json
import math
import os
import stat
from pathlib import Path

HERE=Path(__file__).resolve().parent
CONTRACT=json.loads((HERE/'contract.json').read_text())
ACTION_KEYS={'ranker','feedback_documents','feedback_terms','feedback_weight','softmax_temperature','max_document_frequency_fraction','minimum_document_frequency'}


def require(condition,message):
    if not condition:raise ValueError(message)


def exact_keys(obj,keys):
    require(isinstance(obj,dict) and set(obj)==set(keys),'Unexpected or missing object keys')


def bounded(value,lo,hi,integer=False):
    require(type(value) is int if integer else type(value) in (int,float),'Invalid numeric type')
    require(math.isfinite(value) and lo<=value<=hi,'Numeric value outside declared range')


def validate(policy):
    exact_keys(policy,{'schema_version','domains'})
    require(policy['schema_version']=='review-draft-1','Unsupported schema')
    exact_keys(policy['domains'],{'fiqa','scidocs'})
    for domain,data in policy['domains'].items():
        exact_keys(data,{'root','actions'})
        actions=data['actions']
        require(isinstance(actions,list) and 1<=len(actions)<=16,'Action count must be 1..16')
        for action in actions:
            exact_keys(action,ACTION_KEYS)
            rankers=['bm25'] if domain=='fiqa' else CONTRACT['research']['action_ranges']['ranker']
            require(action['ranker'] in rankers,'Unsupported ranker for domain')
            bounded(action['feedback_documents'],0,20,True)
            bounded(action['feedback_terms'],0,64,True)
            bounded(action['feedback_weight'],0,.6)
            bounded(action['softmax_temperature'],.5,2)
            bounded(action['max_document_frequency_fraction'],.05,.5)
            bounded(action['minimum_document_frequency'],1,5,True)
            used=[action[k]>0 for k in ['feedback_documents','feedback_terms','feedback_weight']]
            require(all(used) or not any(used),'Feedback document/term/weight must all be positive or all zero')
        internal=[0]
        def walk(node,depth=0):
            require(isinstance(node,dict),'Tree node must be an object')
            require(depth<=5,'Tree exceeds depth five')
            if set(node)=={'action'}:
                bounded(node['action'],0,len(actions)-1,True)
                return
            exact_keys(node,{'feature','threshold','left','right'})
            require(node['feature'] in CONTRACT['research']['features'],'Unknown feature')
            bounded(node['threshold'],-1e9,1e9)
            internal[0]+=1
            require(internal[0]<=31,'Too many internal tree nodes')
            walk(node['left'],depth+1);walk(node['right'],depth+1)
        walk(data['root'])
    return policy


def read_policy(path):
    descriptor=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
    with os.fdopen(descriptor,'rb') as f:
        require(stat.S_ISREG(os.fstat(f.fileno()).st_mode),'Policy must be a regular file')
        raw=f.read(65537)
    require(len(raw)<=65536,'Artifact exceeds 64 KiB')
    def pairs(items):
        result={}
        for key,value in items:
            require(key not in result,'Duplicate JSON key')
            result[key]=value
        return result
    return validate(json.loads(raw,object_pairs_hook=pairs))


def choose(policy,domain,features):
    require(set(features)==set(CONTRACT['research']['features']),'Missing numerical features')
    require(all(type(v) in (int,float) and math.isfinite(v) for v in features.values()),'Nonfinite feature')
    node=policy['domains'][domain]['root']
    while 'action' not in node:
        node=node['left'] if features[node['feature']]<=node['threshold'] else node['right']
    return policy['domains'][domain]['actions'][node['action']]


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('policy');a=p.parse_args()
    read_policy(a.policy)
    print('PASS: bounded inert policy schema (retrieval/timing/isolation not validated)')
