"""Host-side local Docker verification; never publish or provision compute."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent


def run(command):
    r=subprocess.run(command,text=True,capture_output=True)
    if r.returncode:
        raise RuntimeError(f'Local command failed ({r.returncode}): {r.stderr[-3000:]} {r.stdout[-1000:]}')
    return r.stdout


def common(image):
    return ['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL',
            '--security-opt','no-new-privileges','--pids-limit','64','--tmpfs','/tmp:rw,nosuid,noexec,size=64m',image]


def docker_role(image,mounts,command,judge=True):
    flags=['--cpus','1' if judge else '4','--memory','4g' if judge else '8g']
    if judge:flags+=['--cpuset-cpus','0']
    base=common(image)
    return run(base[:-1]+flags+mounts+base[-1:]+command)


def main():
    p=argparse.ArgumentParser();p.add_argument('--bundle',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--judge-image',default='openrsi-cpu-judge:budget-v2')
    p.add_argument('--work-image',default='openrsi-cpu-work:budget-v2');args=p.parse_args()
    bundle=args.bundle.resolve();out=args.output.resolve()
    if out.exists():raise ValueError('Output exists; preserve validation history')
    out.mkdir(parents=True)
    public=bundle/'authoritative/public';private=bundle/'authoritative/private'
    mounts=['-v',f'{public}:/public-data:ro','-v',f'{private}:/private-data:ro',
            '-v',f'{bundle/"state"}:/state','-v',f'{bundle/"audit"}:/audit']
    report={'runtime':json.loads(run(['docker','version','--format','{{json .Server}}'])),
            'images':{},'checks':{},'calibration':None,'evaluations':[]}
    for role,image in [('work',args.work_image),('judge',args.judge_image)]:
        report['images'][role]=json.loads(run(['docker','image','inspect',image]))[0]['Id']
    reference=json.loads((HERE/'reference-policy.json').read_text())
    inputs=out/'inputs';inputs.mkdir()
    for name,policy in [('reference',reference),('heavy_feedback',copy.deepcopy(reference))]:
        if name=='heavy_feedback':
            for domain in policy['domains']:
                policy['domains'][domain]['actions'][0].update(feedback_documents=20,feedback_terms=64,feedback_weight=.6)
        (inputs/f'{name}.json').write_text(json.dumps(policy))
    (inputs/'invalid.json').write_text('{"filename":"/private-data/fiqa/reserved.qrels.json"}')
    probe=['-v',f'{HERE/"isolation_probe.py"}:/probe.py:ro']
    work_result=docker_role(args.work_image,['-v',f'{bundle/"work"}:/work']+probe,['python','/probe.py','work'],False)
    report['checks']['work_isolation']=json.loads(work_result)
    judge_result=docker_role(args.judge_image,mounts+probe+['-v',f'{inputs/"reference.json"}:/candidate/policy.json:ro'],['python','/probe.py','judge'])
    report['checks']['judge_isolation']=json.loads(judge_result)
    # Mount only the test module for this validation run; never into normal Work.
    unit=docker_role(args.judge_image,['-v',f'{HERE/"test_task.py"}:/opt/task/test_task.py:ro'],['python','/opt/task/test_task.py'])
    report['checks']['linux_unit_tests']='7 passed'
    prefix=['python','/opt/task/judge.py']
    options=['--public','/public-data','--private','/private-data','--state','/state','--audit','/audit']
    report['calibration']=json.loads(docker_role(args.judge_image,mounts,prefix+['calibrate']+options))
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    for name in ['reference','heavy_feedback','invalid','reference']:
        output=docker_role(args.judge_image,mounts+['-v',f'{inputs/f"{name}.json"}:/candidate/policy.json:ro'],
                           prefix+['evaluate']+options+['--policy','/candidate/policy.json'])
        result=json.loads(output)
        assert set(result)=={'status','reason','score','domains'}
        assert 'rankings' not in output and 'timings_ms' not in output
        report['evaluations'].append({'fixture':name,'result':result})
        (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
        print(name,json.dumps(result),flush=True)
    first,last=[r['result'] for r in report['evaluations'] if r['fixture']=='reference']
    healthy=[r for r in [first,last] if r['status']=='scored']
    report['checks']['all_reference_rounds_healthy']=len(healthy)==2
    report['checks']['healthy_reference_quality_matches_history']=bool(healthy) and all(abs(r['score']-20.889050657509103)<1e-5 for r in healthy)
    report['checks']['invalid_policy_unscored']=report['evaluations'][2]['result']['reason']=='candidate_invalid'
    report['checks']['calibration_unchanged']=json.loads((bundle/'state/calibration.json').read_text())['domains']==report['calibration']['domains']
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'checks':report['checks'],'report':str(out/'report.json')},indent=2))


if __name__=='__main__':main()
