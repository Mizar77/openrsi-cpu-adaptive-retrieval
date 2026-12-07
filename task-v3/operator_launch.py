"""Bind a specific existing calibration to an unmodified Harness invocation."""
import argparse,hashlib,json,os,subprocess
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--calibration',type=Path,required=True)
p.add_argument('--expected-sha256',required=True)
p.add_argument('command',nargs=argparse.REMAINDER)
a=p.parse_args()
value=json.loads(a.calibration.read_text())
assert value['protocol']=='harness-native-v3'
raw=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)
assert hashlib.sha256(raw.encode()).hexdigest()==a.expected_sha256,'Calibration changed'
command=a.command
if command and command[0]=='--':command=command[1:]
assert command,'Supply the real rsi-harness launch command after --'
env=dict(os.environ,OPENRSI_FROZEN_CALIBRATION_JSON=raw,PYTHONHASHSEED='0')
raise SystemExit(subprocess.call(command,env=env))
