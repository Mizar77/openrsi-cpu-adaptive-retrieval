# Budget protocol v2

Independent version of the CPU Judge. Old task code, calibrations and results remain unchanged.

Changes selected from development data only:

- Candidate budget: 4 × frozen pure-BM25 calibration p95 per domain.
- Health: `abs(observed-reference) <= .15*reference + min(.10ms, .10*budget)`.
- Timing control remains `reference-policy.json` (identity BM25).
- Starting quality baseline is `quality-baseline-policy.json`, a stronger development-selected static feedback policy. Its reserved-panel performance has not been evaluated under v2.

The previous bounded-JSON interface, corpus projection, role separation, resource limits and score definition are unchanged. Policy schema stays `review-draft-1`; the protocol version is `budget-v2`.

Evidence: `../budget-study-v1/REPORT.md`. The study used only fit/development data, and twelve fresh containers for noise; no reserved mount, old ledger or old calibration was used. Short ARM/Docker noise validation is not a long-run or x86-64 acceptance claim.

Build the independent images:

```sh
docker build --target work -t openrsi-cpu-work:budget-v2 task-v2
docker build -t openrsi-cpu-judge:budget-v2 task-v2
```

The host `bundle.py` reads the frozen split descriptions and public upstream data. Future full validation must use a new bundle/state directory. Do not run the full `validate_local.py` while restricting research to development-only data: that controller evaluates reserved panels.

This directory is the frozen scientific implementation being released for proposal review. Release status is tracked separately from the historical protocol snapshot. No external compute has been provisioned.
