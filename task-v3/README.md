# Harness-native protocol v3

This version supersedes budget-v2 only after contributor-authorized review update.
The old `task-v2/`, original freeze, proposal and experiments remain unchanged.

## Supported lifetime and authority

1. An operator runs `judge.py calibrate` exactly once on the assigned Linux
   worker, immediately before starting a trajectory, using the same runtime,
   corpus/authority hashes, CPU affinity, numerical threads, interpreter seed
   and address-space limit as evaluation. Calibration uses 200 fit texts/domain,
   five passes, and writes an exclusive-create canonical JSON file. Work is not
   running during this preflight. Failed or rejected preflight does not launch
   a trajectory. An existing calibration output is never overwritten.
2. The operator loads that exact file as `OPENRSI_FROZEN_CALIBRATION_JSON` for
   the Harness launcher. `harness-task.example.toml` declares it under
   `[verifier.env]`, which the pinned Harness resolves for verifier exec only.
   It is not in `[environment.env]`, the Work payload, candidate artifact,
   container Config.Env or candidate-visible logs. Immutable calibration is
   injected anew into every clean Judge; no previous Judge writable layer is
   needed. The evaluator does not recalibrate or alter its budget.
3. Each evaluation checks protocol, domain/budget/guard consistency, worker
   fingerprint and authoritative source/data hash. A failure is unscored.
   Do not move an in-progress trajectory to another worker or replace its
   calibration. A new worker needs a new explicitly separate trajectory.
4. Native `SubmissionService` is the only round-count authority. Task metadata
   sets `max_submissions=20`; operators must not override/increase it. Every
   allocated round counts, including candidate-invalid, latency-invalid,
   evaluator-unscored, timeout and infrastructure-error outcomes. Only the
   unmodified Harness's own `RetryableSubmissionError` rollback remains.
   One identical-policy infrastructure retry is allowed inside an allocated
   Judge round, bounded by its existing timeout; it does not allocate or refund
   another round. Extending research from 24 to 48h does not reset the cap.
5. There is no task ledger, persistent `/state`, shared writable `/audit`,
   dynamic state server or new Harness capability. Audit belongs exclusively
   to each round's supported `/logs/verifier`; do not read earlier round logs
   as trusted input. Candidate `WORKDIR/policy.json` is read-only in Judge.

## Resources and repeatability

Current Harness applies one container envelope to both phases: 4 CPU cores,
8GiB RAM, zero GPUs. Work uses that allowance. The trusted Judge/calibrator
process pins itself to one allowed CPU, sets numerical threads to one and
uses Linux `RLIMIT_AS=4GiB` before loading engines. This is a process limit,
not a claim of a phase-specific 4GiB container cgroup. `PYTHONHASHSEED=0`
must be set before Python startup in both calibration and evaluation; the
adapter refuses any other value. This fixes cross-process vocabulary/tie order
without changing the retrieval formulas or inert policy schema.

## Interfaces

```sh
# Operator pre-run in the assigned worker/runtime, with PYTHONHASHSEED=0:
python judge.py calibrate --public /authority/public --private /authority/private \
  --audit /tmp/preflight-audit --calibration-output /operator/frozen-calibration.json
# Inside each fresh Judge; environment resolved by the unmodified Harness:
python judge.py evaluate --public /authority/public --private /authority/private \
  --audit /logs/verifier/audit --policy /workspace/policy.json
```

The generated verifier writes scalar reward only for a scored outcome. Unscored
outcomes have no numeric reward and expose only the declared bounded diagnostic.
The Harness classifies missing reward as verifier error with score null; it still
consumes the native allocated round. Never substitute zero to manufacture a score.

The JSON asset is a concrete existing operator-preflight output and uses the
existing verifier-env template interface, not an undeployed adapter service.
Actual private dataset packaging and a full LLM-agent trajectory remain part of
later official task validation. `integration-v3/` contains compatibility evidence
using full public corpora, fit calibration and development evaluation only.
