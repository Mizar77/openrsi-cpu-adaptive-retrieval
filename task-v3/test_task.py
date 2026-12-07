"""Meaningful engine, artifact boundary and score-contract checks."""
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest
import numpy as np
import bm25s
from engine import Engine,ndcg,topk,STEM
from policy import read_policy,validate,CONTRACT
from judge import machine_healthy,public_feedback,decode_calibration,canonical,PROTOCOL

HERE=Path(__file__).resolve().parent


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.policy=json.loads((HERE/'reference-policy.json').read_text())
        self.docs=[{'_id':str(i),'title':t,'text':b} for i,(t,b) in enumerate([
            ('alpha title','alpha beta beta'),('beta','gamma delta'),('gamma','alpha delta'),
            ('delta','epsilon zeta')]+[(f'paper {i}',f'word{i} common background') for i in range(20)])]
        path=self.root/'corpus.jsonl';path.write_text(''.join(json.dumps(d)+'\n' for d in self.docs))
        self.engine=Engine(path,'scidocs')

    def tearDown(self):self.temp.cleanup()

    def test_reference_score_parity(self):
        texts=[d['title']+' '+d['text'] for d in self.docs]
        ref=bm25s.BM25(k1=1.5,b=.75,backend='numpy')
        ref.index(bm25s.tokenize(texts,stemmer=STEM,show_progress=False),show_progress=False)
        for text in ['alpha','beta beta','alpha gamma','unknownxyz']:
            ts=bm25s.tokenize([text],stemmer=STEM,return_ids=False,show_progress=False)[0]
            from collections import Counter
            weights=Counter(self.engine.vocab[t] for t in ts if t in self.engine.vocab)
            np.testing.assert_allclose(self.engine._score('bm25',weights,-1),ref.get_scores(ts),rtol=1e-5,atol=1e-6)

    def test_self_exclusion_and_stable_ties(self):
        rank=self.engine.retrieve('alpha','0',self.policy)
        self.assertNotIn(0,rank);self.assertEqual(len(rank),10)
        self.assertEqual(topk(np.zeros(4),3).tolist(),[0,1,2])
        self.assertEqual(topk(np.array([-np.inf,0]),10).tolist(),[1])

    def test_field_formula(self):
        e=self.engine;b=.75;k=1.2
        lengths=np.asarray(e.body.sum(axis=1)).ravel();term=e.vocab['alpha']
        for weight in [1,2,4]:
            for doc in range(4):
                tf=e.body[doc,term]/(1-b+b*lengths[doc]/lengths.mean())+weight*e.title[doc,term]
                self.assertAlmostEqual(float(e.indexes[f'bm25f_title{weight}'][doc,term]),float(e.idf[term]*tf/(tf+k)),places=6)

    def test_feedback_and_oov_deterministic(self):
        p=copy.deepcopy(self.policy);action=p['domains']['scidocs']['actions'][0]
        action.update(feedback_documents=20,feedback_terms=64,feedback_weight=.6,ranker='bm25f_title4')
        validate(p)
        first=self.engine.retrieve('alpha beta','none',p)
        self.assertEqual(first.tolist(),self.engine.retrieve('alpha beta','none',p).tolist())
        self.assertEqual(self.engine.retrieve('unknownxyz','none',p).tolist(),list(range(10)))

    def test_ndcg_independent(self):
        score=ndcg(self.engine,[1,0,2],{'0':1,'1':1},'none')
        self.assertAlmostEqual(score,1)
        score=ndcg(self.engine,[2,0,1],{'0':1},'none')
        self.assertAlmostEqual(score,1/math.log2(3))
        self.assertEqual(ndcg(self.engine,[2,3],{'0':1},'none'),0)

    def test_schema_and_files(self):
        for raw in [b'{"schema_version":"review-draft-1","schema_version":"bad"}',b'not json',b' '*65537]:
            path=self.root/'candidate.json';path.write_bytes(raw)
            with self.assertRaises((ValueError,TypeError)):read_policy(path)
        link=self.root/'link.json';link.symlink_to(HERE/'reference-policy.json')
        with self.assertRaises((ValueError,OSError)):read_policy(link)
        for key,value in [('filename','/private/qrels.json'),('feedback_weight',float('nan')),('feedback_documents',True)]:
            bad=copy.deepcopy(self.policy);bad['domains']['fiqa']['actions'][0][key]=value
            with self.assertRaises(ValueError):validate(bad)

    def test_public_feedback_and_health(self):
        r=public_feedback({'fiqa':.2,'scidocs':.4},{'fiqa':.8,'scidocs':1.2},'latency_budget')
        self.assertIsNone(r['score']);self.assertEqual(set(r),{'status','reason','score','domains'})
        self.assertEqual(public_feedback({'fiqa':.2,'scidocs':.4},{'fiqa':.8,'scidocs':.9})['score'],30)
        self.assertTrue(machine_healthy(1.1,1));self.assertFalse(machine_healthy(1.26,1));self.assertFalse(machine_healthy(.74,1))
        self.assertTrue(machine_healthy(.5,.4));self.assertFalse(machine_healthy(.6,.4))
        validate(json.loads((HERE/'quality-baseline-policy.json').read_text()))


class CalibrationTests(unittest.TestCase):
    def test_frozen_calibration_rejects_ambiguous_or_changed_contract(self):
        value={'protocol':PROTOCOL,'domains':{d:{'reference_ms':1.,'budget_ms':4.,'health_absolute_margin_ms':.1} for d in ['fiqa','scidocs']}}
        self.assertEqual(decode_calibration(canonical(value)),value)
        cases=['', ' '*16385, '{"protocol":"x","protocol":"y"}', canonical(dict(value,protocol='budget-v2'))]
        for raw in cases:
            with self.assertRaises((ValueError,KeyError,TypeError)):decode_calibration(raw)
        bad=copy.deepcopy(value);bad['domains']['fiqa']['budget_ms']=8
        with self.assertRaises(ValueError):decode_calibration(canonical(bad))
        bad=copy.deepcopy(value);bad['domains']['scidocs']['reference_ms']=True
        with self.assertRaises(ValueError):decode_calibration(canonical(bad))

class RewardTests(unittest.TestCase):
    def test_unscored_outcome_has_no_fabricated_numeric_reward(self):
        from verifier import write_feedback
        import contextlib,io
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            with contextlib.redirect_stdout(io.StringIO()):
                write_feedback(folder,{'status':'scored','score':21.})
                self.assertEqual(json.loads((folder/'reward.json').read_text()),{'reward':21.})
                write_feedback(folder,public_feedback({}, {}, 'infrastructure_unstable'))
                self.assertFalse((folder/'reward.json').exists())
                write_feedback(folder,public_feedback({}, {}, 'candidate_invalid'))
                self.assertFalse((folder/'reward.json').exists())

if __name__=='__main__':unittest.main()
