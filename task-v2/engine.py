"""Evaluator-owned CPU engine. No candidate modules, pickle, network or labels."""
import os
for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):
    os.environ[key]='1'
from collections import Counter
import json
from pathlib import Path
import bm25s
import numpy as np
from scipy import sparse
import Stemmer
from policy import CONTRACT,choose

STEM=Stemmer.Stemmer('english')
FEATURES=CONTRACT['research']['features']


def topk(scores,k=10):
    k=min(k,int(np.isfinite(scores).sum()))
    if k<=0:return np.empty(0,dtype=int)
    top=np.argpartition(-scores,k-1)[:k]
    possible=np.flatnonzero(scores>=scores[top].min())
    return possible[np.lexsort((possible,-scores[possible]))][:k]


class Engine:
    def __init__(self,corpus_path,domain):
        self.domain=domain
        with Path(corpus_path).open() as handle:docs=[json.loads(line) for line in handle]
        self.ids=[str(d['_id']) for d in docs];self.idmap={d:i for i,d in enumerate(self.ids)}
        self.n=len(docs)
        titles=[d['title'] for d in docs];bodies=[d['text'] for d in docs]
        encoded=bm25s.tokenize(titles+bodies,stemmer=STEM,return_ids=True,show_progress=False)
        self.vocab=encoded.vocab
        def matrix(rows):
            indices=[];values=[];indptr=[0]
            for row in rows:
                c=Counter(row);indices.extend(c);values.extend(c.values());indptr.append(len(indices))
            return sparse.csr_matrix((np.asarray(values,dtype=np.float32),np.asarray(indices,dtype=np.int32),np.asarray(indptr,dtype=np.int32)),shape=(self.n,len(self.vocab)))
        self.title=matrix(encoded.ids[:self.n]);self.body=matrix(encoded.ids[self.n:])
        self.counts=(self.title+self.body).tocsr();self.counts.sort_indices()
        self.length=np.asarray(self.counts.sum(axis=1)).ravel()
        self.df=np.asarray((self.counts>0).sum(axis=0)).ravel()
        self.idf=np.log1p((self.n-self.df+.5)/(self.df+.5)).astype(np.float32)
        self.indexes={'bm25':self._index(1.5,.75)}
        if domain=='scidocs':
            for weight in [1,2,4]:self.indexes[f'bm25f_title{weight}']=self._index(1.2,.75,weight)
        # All query-invariant filtering is precomputed for both policies equally.
        self.df_fraction=self.df/self.n

    def _index(self,k,b,title_weight=None):
        if title_weight is None:
            tf=self.counts.copy();norm=1-b+b*self.length/max(self.length.mean(),1)
            tf.data/=np.repeat(norm,np.diff(tf.indptr))
        else:
            body=self.body.copy();title=self.title.copy();length=np.asarray(body.sum(axis=1)).ravel()
            norm=1-b+b*length/max(length.mean(),1)
            body.data/=np.repeat(norm,np.diff(body.indptr));title.data*=title_weight
            tf=(body+title).tocsr()
        tf.data=tf.data/(tf.data+k);tf.data*=self.idf[tf.indices]
        return tf.tocsc()

    def _score(self,ranker,weights,exclude):
        index=self.indexes[ranker];scores=np.zeros(self.n,dtype=np.float32)
        for term,weight in weights.items():
            start,end=index.indptr[term:term+2]
            scores[index.indices[start:end]]+=weight*index.data[start:end]
        if exclude>=0:scores[exclude]=-np.inf
        return scores

    def _features(self,ts,weights,scores,rank):
        terms=list(weights);idf=self.idf[terms] if terms else np.zeros(1)
        s=scores[rank[:10]].astype(float);s0=max(float(s[0]),1e-6)
        second=s[1] if len(s)>1 else s[0]
        p=np.exp(np.clip((s-s.max())/max(s.std(),1e-6),-60,0));p/=p.sum()
        values=[len(ts),len(weights),1-sum(weights.values())/max(len(ts),1),idf.mean(),idf.max(),idf.std(),
                self.df[terms].sum()/self.n if terms else 0,s0,(s[0]-second)/s0,s.std()/max(abs(s.mean()),1e-6),s.mean(),-(p*np.log(p+1e-12)).sum()]
        return dict(zip(FEATURES,map(float,values)))

    def retrieve(self,text,excluded_id,policy):
        ts=bm25s.tokenize([text],stemmer=STEM,return_ids=False,show_progress=False)[0]
        weights=Counter(self.vocab[t] for t in ts if t in self.vocab)
        exclude=self.idmap.get(excluded_id,-1)
        scores=self._score('bm25',weights,exclude);rank=topk(scores)
        if len(rank)==0:return rank
        feature=self._features(ts,weights,scores,rank)
        action=choose(policy,self.domain,feature)
        if not weights:return rank
        ranker=action['ranker']
        if ranker!='bm25':scores=self._score(ranker,weights,exclude);rank=topk(scores)
        if action['feedback_documents']==0:return rank
        # Initial depth includes up to 20 feedback documents, independently of top10 output.
        feedback=topk(scores,action['feedback_documents'])
        s=scores[feedback].astype(float)
        p=np.exp((s-s.max())/(max(s.std(),1e-6)*action['softmax_temperature']));p/=p.sum()
        rows=self.counts[feedback].copy()
        rows.data/=np.repeat(np.maximum(self.length[feedback],1),np.diff(rows.indptr))
        rm=np.asarray(rows.T@p).ravel()
        rm[(self.df_fraction>action['max_document_frequency_fraction'])|(self.df<action['minimum_document_frequency'])]=0
        terms=topk(rm,action['feedback_terms']);terms=terms[rm[terms]>0]
        if not len(terms):return rank
        alpha=action['feedback_weight'];total=rm[terms].sum()
        expanded={i:(1-alpha)*c/sum(weights.values()) for i,c in weights.items()}
        for i in terms:expanded[i]=expanded.get(i,0)+alpha*rm[i]/total
        return topk(self._score(ranker,expanded,exclude))


def ndcg(engine,ranking,relevance,excluded_id):
    ideal=sorted([v for d,v in relevance.items() if v>0 and d!=excluded_id],reverse=True)[:10]
    denominator=sum((2**v-1)/np.log2(i+2) for i,v in enumerate(ideal))
    if not denominator:raise ValueError('Panel query has no eligible relevance')
    numerator=sum((2**max(relevance.get(engine.ids[int(d)],0),0)-1)/np.log2(i+2) for i,d in enumerate(ranking[:10]))
    return float(numerator/denominator)
