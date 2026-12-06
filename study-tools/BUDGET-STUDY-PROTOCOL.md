# Development-only budget and noise study v1

Written before running the study, 2026-12-03. Preserve all earlier Judge results, images and calibration files. Do not mount reserved assets or evaluate reserved queries.

## Budget study

Use the existing text-projected full corpora, 200 fit queries/domain for calibration, and all development queries (FiQA 500, SciDocs 300). Run the existing trusted engine in the same one-pinned-CPU/4GiB, no-network Linux container. Load both domain engines and use the existing symmetric cyclic-GC policy.

Calibrate reference p95 with five fit passes once. Measure candidate policy p95 using three development passes. Compare fixed multipliers 2, 4 and 8 against this frozen calibration. Also measure reference controls before/after every policy and report both fixed-budget classification and locally normalized cost. Keep unstable observations in the diagnostic data, marked as such; never silently present them as accepted Judge scores.

Predefined policy menu: identity BM25; static PRF (3 documents/8 terms, weights .2/.4); (10/16, .2/.4); (10/32, .2); (20/64, .2/.6); query-length-gated short feedback; low/high-NQC-gated short feedback using the median fit NQC; for SciDocs, three field weights and field4 plus medium feedback. Ordering is deterministic and shuffled, not chosen after observing quality. This diagnoses budget structure, not a new optimized algorithm or proof that every possible policy was explored.

Select the smallest multiplier whose development envelope captures at least 90% of the quality improvement attainable by the predefined 8x envelope in each domain where that improvement is positive. An 8x envelope is only an empirical menu envelope, not an oracle over all policies. Prefer a lower multiplier that retains a nontrivial quality/latency trade-off. Report sensitivity when fixed-calibration and local-control classifications disagree. If 8x produces no gain or all candidate measurements are unstable, make no unsupported claim about budget adequacy.

## Independent machine-noise study

Run twelve fresh containers sequentially, no concurrent local computation. Each container loads both engines and measures three five-pass reference blocks/domain using the same 200 fit texts only. Keep block ordering fixed. Round 1–8 select a health rule; rounds 9–12 validate it without changing the selected rule. No query relevance labels are used in this experiment. Record CPU time/wall time and cgroup throttling diagnostics as possible evidence, without assuming they prove the cause of noise.

The original factor-1.15 guard remains a comparison. Consider a symmetric combined guard `abs(observed - frozen_reference) <= 0.15 * frozen_reference + A`, where A is selected from {0, .05, .10, .15, .20} milliseconds. Choose the smallest A covering at least 95% of selection blocks in each domain, subject to A being at most 10% of the selected task's budget in either domain. Require at least 90% validation-block coverage in each domain before recommending it. This is a short local calibration study, not a 24-hour or cross-machine reliability guarantee. If no candidate meets these conditions, retain an unresolved stable-worker requirement rather than widening the guard further.

Never relax the candidate's own latency budget, discard failed rounds, replace the frozen reference, select the fastest run, or use reserved-query results to select a multiplier/health rule. Do not submit, publish or provision compute.
