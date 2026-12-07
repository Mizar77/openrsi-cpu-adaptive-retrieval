# Native Harness compatibility probe

This is author-side integration validation, not a task runtime dependency.
`REPORT.md` explains results and limits; `RESULT.json` records the real 20-round
run. Fixture round 4 intentionally reports an unscored infrastructure outcome;
that hook exists only in the fixture, never in `task-v3/verifier.py`.

Use Python 3.12 and the exact upstream checkout:

```sh
git clone https://github.com/OpenRSI-Foundation/OpenRSI-Index.git /tmp/openrsi-check
git -C /tmp/openrsi-check checkout 7a305eb4df0f2a734f64cb113fcb5e3d98a55dea
python3.12 -m venv /tmp/native-check-env
/tmp/native-check-env/bin/pip install /tmp/openrsi-check/RSI-Harness pytest
```

First download/extract the public BEIR assets per the repository README and
produce an allowlisted Work export with `task-v3/bundle.py` to a new directory.
Only its `work/data/` is passed to fixture preparation. The public source
contains split IDs but no raw data; the runtime export must never include this
whole authoring repository.

```sh
# Use a new base tag; do not overwrite historical image tags.
docker build --target work -t openrsi-cpu-work:v3-validation-base task-v2
python integration-v3/prepare_fixture.py --work-data NEW_BUNDLE/work/data \
  --output /tmp/native-probe --base-image openrsi-cpu-work:v3-validation-base
docker build -t openrsi-cpu-native-v3-smoke /tmp/native-probe/harbor-task/environment
docker run --rm --network none --cpus 4 --memory 8g \
  -v /tmp/native-probe/harbor-task/tests:/tests:ro \
  -v /tmp/native-probe/operator:/output \
  openrsi-cpu-native-v3-smoke python /tests/runtime/judge.py calibrate \
  --public /opt/corpus --private /tests/authority --audit /tmp/preflight-audit \
  --calibration-output /output/frozen-calibration.json
/tmp/native-check-env/bin/python integration-v3/validate_harness.py \
  --harness-root /tmp/openrsi-check/RSI-Harness --validation-root /tmp/native-probe
```

The one calibration container's output mount is an operator pre-run action,
not a persistent task mount in Judge. During evaluation there are no task state
mounts; supported round logs and read-only WORKDIR are supplied by the Harness.
Preparation refuses to overwrite an existing directory and verifies that query
IDs are fit/dev, not the true reserved IDs. Never publish the generated raw
fixture authorities or feed them to the research Work Agent.

For a real trajectory, the existing `task-v3/operator_launch.py` binds a
specific preflight calibration hash to an unmodified `rsi-harness` command;
`task-v3/harness-task.example.toml` shows its supported verifier-env declaration.
That operator launch is distinct from this direct Runner compatibility probe.
