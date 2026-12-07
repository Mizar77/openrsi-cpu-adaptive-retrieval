# Current protocol: Harness-native v3

The native adapter in [`task-v3/`](task-v3/README.md) replaces the original
stateful interface. See [`integration-v3/REPORT.md`](integration-v3/REPORT.md)
for actual frozen-calibration injection and native submission-accounting tests.
All old `task-v2/` code, protocol and results below are historical and preserved.
No final OpenRSI inclusion or complete agent trajectory is claimed.

---

# CPU-Budgeted Adaptive Lexical Retrieval

OpenRSI initial task proposal supporting source, protocol `budget-v2`.
Contributor: Ting Xu. Upstream: [BM25S](https://github.com/xhluca/bm25s),
commit `078b64e5e4f8990a880b24dbc1ea58f8fadfe84a` (tag `0.2.14`).
This is a benchmark-owned fixed-engine overlay, not an upstream BM25S release.

Learn query-adaptive lexical feedback under a per-domain p95 budget of four
times a frozen pure-BM25 reference, using only CPUs. Quality baseline is the
development-selected static PRF in `task-v2/quality-baseline-policy.json`;
timing control is the separate `reference-policy.json`.

## Reviewer entry points

- `task-v2/`: existing evaluator, policy schema, baselines and resource images.
- `proposal-review/protocol-v2-frozen.json`: development-only rule selection
  and original source hashes. The original freeze is preserved verbatim;
  release NOTICE/LICENSE changes do not alter those scientific source files.
- `budget-study-v1/REPORT.md`: budget/noise study and limitations.
- `budget-study-v1/budget.json`, `noise-01.json` through `noise-12.json`:
  raw developer measurements; no query text, qrels, or per-query ranks.
- `study-tools/`: original probe and analysis logic. The analyzer resolves
  `budget-study-v1` relative to its parent directory. Re-analysis overwrites
  summary.json, so use a disposable checkout to preserve historical evidence.

This whole repository is for task authors/reviewers. **Do not deliver it as a
Work workspace.** Only `bundle/work/` from the allowlist packager is a Work
payload. The repository includes public split definitions and authoring results.
Reserved panels are public upstream and were used in older authoring pilots;
no pristine hidden-test claim is made. Budget-v2 has not scored reserved data.

## Data and local use

Data are not redistributed. Download official BEIR archives separately:

- [FiQA](https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/fiqa.zip),
  expected MD5 `17918ed23cd04fb15047f73e6c3bd9d9`.
- [SciDocs](https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scidocs.zip),
  expected MD5 `38121350fc3a4d2f48850f6aff52e4a9`.

Extract into `data/fiqa/` and `data/scidocs/`. The existing packager verifies
all source-file SHA256 values in `task-v2/splits/*.json` and refuses changed
assets. It projects corpus rows to `_id/title/text`, removing relation metadata.

```sh
python3 -m venv .venv
.venv/bin/pip install -r task-v2/requirements.txt
(cd task-v2 && ../.venv/bin/python -m unittest test_task)
docker build --target work -t openrsi-cpu-work:budget-v2 task-v2
docker build --target judge -t openrsi-cpu-judge:budget-v2 task-v2
.venv/bin/python task-v2/bundle.py bundle-v2
```

Packaging does not score reserved queries. The author-side `validate_local.py`
controller does score them: do not run it when restricted to development-only
research. No container needs a Docker socket; Docker is only the author's outer
launcher. No GPU, external inference API or paid compute is needed.

The local role-container checks are not official RSI-Harness validation.
Fresh hidden-Judge wiring, protected trajectory state, long-run timing, final
baseline scoring and a full research-agent trajectory remain later validation.
No benchmark acceptance is claimed.

## Licenses

New overlay code: MIT, copyright 2026 Ting Xu. Upstream BM25S attribution and
MIT text are separately preserved. Dataset licenses remain independent; see
`task-v2/NOTICE`. Historical evidence is retained without rewriting its values.
