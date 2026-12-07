"""Real Harness JudgeRunner + SubmissionService over fresh local CPU containers.

The official network=none integration fixture supplies Docker transport when
host firewall ownership is unavailable. No Harness source or accounting is patched.
Only fit/dev authorities are used. This is not a full LLM-agent trajectory.
"""
from __future__ import annotations
import argparse, hashlib, json, subprocess, sys
from pathlib import Path, PurePosixPath
from uuid import uuid4

p=argparse.ArgumentParser()
p.add_argument('--harness-root',type=Path,required=True)
p.add_argument('--validation-root',type=Path,required=True)
a=p.parse_args()
h=a.harness_root.resolve();v=a.validation_root.resolve();sys.path.insert(0,str(h))
import docker
from rsi_harness.models import CompileOptions, ContainerSpec, ContainerVolumeMount, ImagePlan, RootfsSnapshotMode
from rsi_harness.runtime.artifacts import RunArtifactWriter
from rsi_harness.runtime.docker import DockerContainerRuntime
from rsi_harness.runtime.judge import JudgeRunner
from rsi_harness.runtime.rootfs_snapshot import DockerRootfsSnapshotBackend
from rsi_harness.runtime.workdir_volume import DockerWorkdirVolumeBackend
from rsi_harness.runtime.submissions import SubmissionService,SubmissionClosedError
from rsi_harness.runtime.artifacts import _SystemClock
from rsi_harness.task.compiler import HarborTaskCompiler
from tests.factories import make_run_plan
from tests.integration.test_shared_root_judge import _LifecycleObserver,_NetworkNoneJudgeFactory,_NetworkNoneJudgeRound

class CollectingRound(_NetworkNoneJudgeRound):
    def start(self,container):
        super().start(container)
        if container.container_id in self._runtime._private_log_targets:
            self._runtime._initialize_private_judge_logs(container)
    def exec(self,*args,**kwargs):
        result=super().exec(*args,**kwargs)
        self._runtime.collect_private_judge_logs(args[0])
        return result

class Factory(_NetworkNoneJudgeFactory):
    def __call__(self,*args,**kwargs):
        result=super().__call__(*args,**kwargs)
        result.__class__=CollectingRound
        return result

url=json.loads(subprocess.check_output(['docker','context','inspect'],text=True))[0]['Endpoints']['docker']['Host']
client=docker.DockerClient(base_url=url);client.ping()
image=client.images.get('openrsi-cpu-native-v3-smoke');task=v/'harbor-task'
definition=HarborTaskCompiler().compile(task,CompileOptions(primary_reward='reward'))
assert definition.verifier.clean_image and definition.verifier.max_submissions==20
assert 'OPENRSI_FROZEN_CALIBRATION_JSON' in definition.verifier.secret_env_names
raw=(v/'operator/frozen-calibration.json').read_text().strip()
calibration_hash=hashlib.sha256(raw.encode()).hexdigest()
run_id='native-v3-'+uuid4().hex;data=v/run_id;data.mkdir()
volume_backend=DockerWorkdirVolumeBackend(client)
volume=volume_backend.create(volume_backend.plan(run_id=run_id,task_id=definition.task_id,target=PurePosixPath('/workspace')))
work=None;service=None
try:
    runtime=DockerContainerRuntime(client,run_id=run_id,task_id=definition.task_id,role='work',
        task_source_dir=task,allowed_mount_roots=(data,))
    spec=ContainerSpec(image=image.id,command=('/bin/sleep','infinity'),workdir=PurePosixPath('/workspace'),
        user='10001:10001',cpus=4,memory_mb=8192,
        volume_mounts=(ContainerVolumeMount(volume=volume,target=PurePosixPath('/workspace'),read_only=False),))
    ref=runtime.create(spec);runtime.attest_workdir_volume_mount(ref,spec.volume_mounts[0])
    work=client.containers.get(ref.container_id);work.start()
    def work_cmd(code):
        result=work.exec_run(['python','-c',code]);assert result.exit_code==0,result.output.decode();return result.output.decode()
    isolation=json.loads(work_cmd("import os,json;print(json.dumps({'calibration_env_absent':'OPENRSI_FROZEN_CALIBRATION_JSON' not in os.environ,'tests_absent':not os.path.exists('/tests/runtime/judge.py')}))"))
    assert all(isolation.values())
    work_cmd("from pathlib import Path;import shutil;shutil.copyfile('/opt/task/quality-baseline-policy.json','/workspace/policy.json');Path('/workspace/calibration.json').write_text('{\"budget_ms\":999999}')")
    plan=make_run_plan(data).model_copy(update={'task':definition,'images':ImagePlan(
        base_ref=image.id,work_ref=image.id,judge_ref=image.id,base_digest=image.id,
        work_digest=image.id,judge_digest=image.id,workdir=PurePosixPath('/workspace'),
        work_user='10001:10001',judge_user='10001:10001',rootfs_snapshot_mode=RootfsSnapshotMode.SPLIT_WORKDIR)})
    observer=_LifecycleObserver(client)
    factory=Factory(client=client,run_id=run_id,task_id=definition.task_id,task_source_dir=task,
        data_root=data,observer=observer,work_container=ref)
    writer=RunArtifactWriter(plan,run_id=run_id);writer.start()
    runner=JudgeRunner(run_id=run_id,workdir_volume=volume,special_file_check=volume_backend.special_files,
        work_runtime=runtime,judge_runtime_factory=factory,snapshot_backend=DockerRootfsSnapshotBackend(client),
        artifact_writer=writer,quiescence_checker=lambda *_:None,lifecycle_observer=observer,
        verifier_secret_env={'OPENRSI_FROZEN_CALIBRATION_JSON':raw})
    service=SubmissionService(evaluator=runner,artifact_writer=writer,clock=_SystemClock())
    token=service.register(run_id=run_id,run_plan=plan,work_container=ref,max_submissions=20,cooldown_seconds=0)
    rounds=[]
    for number in range(1,21):
        # Two real quality runs, then malformed policies. Round 4 additionally
        # reports a synthetic infrastructure-only outcome via the fixture wrapper.
        if number==3:work_cmd("from pathlib import Path;Path('/workspace/policy.json').write_text('invalid json')")
        if number==4:work_cmd("from pathlib import Path;Path('/workspace/smoke-infrastructure-only').touch()")
        if number==5:work_cmd("from pathlib import Path;Path('/workspace/smoke-infrastructure-only').unlink()")
        feedback=service.submit(token)
        report=service._reports[-1]
        proof=plan.paths.logs/'runs'/run_id/definition.task_id/'verifier'/report.round_id/'audit/calibration-proof.json'
        assert proof.exists(),(report.status,report.error,report.output)
        identity=json.loads(proof.read_text());assert identity['calibration_sha256']==calibration_hash
        assert identity['affinity']==[0] and identity['address_space_limit_bytes']==4*1024**3
        assert not identity['persistent_state']
        inspected=observer.judges[report.round_id]
        assert inspected['image_id']==image.id
        assert all(not x.startswith('OPENRSI_FROZEN_CALIBRATION_JSON=') for x in inspected['config'].get('Env',[]))
        assert not any(m.get('Destination') in ['/state','/audit'] for m in inspected['mounts'])
        work_mount=[m for m in inspected['mounts'] if m.get('Destination')=='/workspace']
        assert len(work_mount)==1 and not work_mount[0]['RW']
        rounds.append({'round':number,'round_id':report.round_id,'status':report.status.value,
            'score':report.score,'error':report.error,'output':report.output,'calibration_sha256':identity['calibration_sha256'],
            'container_id':inspected['container_id'],'same_clean_image':True,'remaining':20-number})
        if number <= 2 and report.score is not None:
            audit_dir=proof.parent
            measured=json.loads(sorted(audit_dir.glob('retry-*.json'))[-1].read_text())
            ranks={d:x['candidate']['rankings'] for d,x in measured['domains'].items()}
            rounds[-1]['rankings_sha256']=hashlib.sha256(json.dumps(ranks,sort_keys=True).encode()).hexdigest()
        print(json.dumps({'round':number,'status':report.status.value,'score':report.score,'output':report.output[:160]}),flush=True)
    try:service.submit(token)
    except SubmissionClosedError:cap_rejected=True
    else:raise AssertionError('21st allocated round accepted')
    assert len(service._reports)==20
    assert len({x['container_id'] for x in rounds})==20
    assert 'infrastructure_unstable' in rounds[3]['output'] and rounds[3]['score'] is None
    assert all(x['score'] is not None for x in rounds[:2]),'Need two healthy real development rounds'
    assert rounds[0]['score']==rounds[1]['score'] and rounds[0]['rankings_sha256']==rounds[1]['rankings_sha256'],'Cross-container ranking changed'
    summary={'status':'passed','harness_revision':subprocess.check_output(['git','-C',str(h),'rev-parse','HEAD'],text=True).strip(),
        'image_id':image.id,'data_boundary':'fit/development only; no reserved queries/qrels','work_isolation':isolation,
        'canonical_calibration_sha256':calibration_hash,'fresh_judges':20,'native_allocations':20,
        'twenty_first_rejected':cap_rejected,'evaluator_unscored_consumes_round':True,
        'cross_container_rankings_identical':True,'pythonhashseed':'0','work_shadow_calibration_ignored':True,'no_persistent_judge_mounts':True,
        'secret_value_absent_from_container_config':True,'rounds':rounds,
        'transport':'official network=none Docker integration fixture plus production private-log initialization/collection',
        'limits':'No full LLM-agent trajectory, long-run deployment, production firewall or x86 validation.'}
    (v/'RESULT.json').write_text(json.dumps(summary,indent=2)+'\n')
    print('PASS: frozen authority, native counting, fresh Judges and cap',flush=True)
finally:
    if service:service.close()
    if work:
        work.reload()
        if work.attrs['State'].get('Paused'):work.unpause()
        work.remove(force=True)
    # Exact run-scoped resource cleanup only.
    for c in client.containers.list(all=True,filters={'label':f'rsi-harness.run-id={run_id}'}):c.remove(force=True)
    for vol in client.volumes.list(filters={'label':f'rsi-harness.run-id={run_id}'}):
        try:vol.remove(force=True)
        except Exception:pass
