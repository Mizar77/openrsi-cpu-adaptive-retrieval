"""Apply preregistered selection rules; never read reserved-query artifacts."""
import json
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'budget-study-v1'
budget=json.loads((OUT/'budget.json').read_text())
noise=[json.loads((OUT/f'noise-{i:02d}.json').read_text()) for i in range(1,13)]
summary={'data_boundary':'fit/dev only; reserved assets never mounted','domains':{},'noise':{},'selection':{}}
for domain,data in budget['domains'].items():
    policies=data['results'];base=data['calibration']['median_pass_p95_ms']
    identity=next(r['ndcg10'] for r in policies if r['name']=='identity')
    envelopes={}
    for mode,key in [('frozen','cost_ratio_frozen'),('local_control','cost_ratio_local')]:
        rows={}
        for m in [2,4,8]:
            feasible=[r for r in policies if r[key]<=m]
            best=max(feasible,key=lambda r:r['ndcg10']) if feasible else None
            rows[str(m)]={'feasible_count':len(feasible),'total_policies':len(policies),
                          'best_policy':best['name'] if best else None,'best_ndcg10':best['ndcg10'] if best else None,
                          'budget_ms':m*base if mode=='frozen' else None}
        gain=rows['8']['best_ndcg10']-identity
        for row in rows.values():
            row['gain_over_identity']=row['best_ndcg10']-identity
            row['fraction_of_8x_gain']=(row['best_ndcg10']-identity)/gain if gain>1e-12 else None
        envelopes[mode]=rows
    summary['domains'][domain]={'reference_ms':base,'identity_ndcg10':identity,'envelopes':envelopes,
        'original_guard_pass_count':sum(r['original_guard_passed'] for r in policies),'policy_count':len(policies)}

def select_multiplier(mode):
    for m in [2,4,8]:
        fractions=[d['envelopes'][mode][str(m)]['fraction_of_8x_gain'] for d in summary['domains'].values()]
        if all(x is None or x>=.9-1e-12 for x in fractions):return m
    return None

chosen=select_multiplier('frozen');local=select_multiplier('local_control')
summary['selection'].update(budget_multiplier_frozen=chosen,budget_multiplier_local_control=local,
                            budget_choice_sensitive_to_drift=chosen!=local)
for domain,data in budget['domains'].items():
    reference=data['calibration']['median_pass_p95_ms']
    fit=np.asarray([b['median_pass_p95_ms'] for r in noise[:8] for b in r['domains'][domain]['blocks']])
    check=np.asarray([b['median_pass_p95_ms'] for r in noise[8:] for b in r['domains'][domain]['blocks']])
    all_values=np.r_[fit,check]
    candidates=[]
    for margin in [0,.05,.10,.15,.20]:
        allowed=margin<=.1*chosen*reference+1e-12
        candidates.append({'absolute_margin_ms':margin,'within_budget_noise_cap':bool(allowed),
            'selection_coverage':float((abs(fit-reference)<=.15*reference+margin).mean()),
            'validation_coverage':float((abs(check-reference)<=.15*reference+margin).mean())})
    blocks=[b for r in noise for b in r['domains'][domain]['blocks']]
    summary['noise'][domain]={'reference_ms':reference,'selection_blocks':len(fit),'validation_blocks':len(check),
        'observed_min_ms':float(all_values.min()),'observed_max_ms':float(all_values.max()),
        'observed_median_ms':float(np.median(all_values)),
        'original_factor_guard_selection_coverage':float(((fit/reference>=1/1.15)&(fit/reference<=1.15)).mean()),
        'original_factor_guard_validation_coverage':float(((check/reference>=1/1.15)&(check/reference<=1.15)).mean()),
        'candidate_guards':candidates,
        'cgroup_throttled_intervals':sum(b['cgroup_delta'].get('nr_throttled',0) for b in blocks),
        'cgroup_throttled_seconds':sum(b['cgroup_delta'].get('throttled_usec',0) for b in blocks)/1e6,
        'median_cpu_wall_ratio':float(np.median([b['cpu_seconds']/b['wall_seconds'] for b in blocks]))}

margin=None
for a in [0,.05,.10,.15,.20]:
    records=[next(c for c in d['candidate_guards'] if c['absolute_margin_ms']==a) for d in summary['noise'].values()]
    if all(c['within_budget_noise_cap'] and c['selection_coverage']>=.95 for c in records):margin=a;break
# Validation data only accept/reject the selected margin; never choose another A from validation.
validation_pass=False
if margin is not None:
    validation_pass=all(next(c for c in d['candidate_guards'] if c['absolute_margin_ms']==margin)['validation_coverage']>=.9 for d in summary['noise'].values())
summary['selection'].update(health_absolute_margin_ms_selected=margin,
    health_rule_validation_passed=validation_pass,
    health_rule_recommended=bool(validation_pass and chosen==local),
    note='Short native ARM/Docker study; not long-run or cross-machine validation. No reserved query was evaluated.')
(OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
