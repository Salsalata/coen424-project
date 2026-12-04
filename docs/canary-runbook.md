# Canary runbook

The strangler facade is **Cloud Run's traffic split** between two revisions of
`recommendation-service`: tag `rules-v1` (rules) and tag `agent-v2` (Gemini agent);
Cloud Run tags need at least 3 characters, so not just `v1`/`v2`. Same API,
same image; the `RECOMMENDER` environment variable picks the decision-maker.
Steps follow the REST lecture (slide 35) and the project's canary criteria.

## Criteria table (defined before the canary starts)

Thresholds `X` (latency) and `Y` (cost) were set on 2026-11-21 from the 10% baseline
below, **before** any further canary step.

| Metric | How it is measured | Threshold | Action if violated |
| --- | --- | --- | --- |
| Availability | 5xx and timeouts of the v2 revision (dashboard tile 2; `error_rate_pct` in `deploy/report.sh`) | ≤ 1% | `deploy/canary.sh 0` (roll back) |
| Latency | p95 latency of the v2 revision (dashboard tile 3; `latency_ms_p95`) | **X = 4,000 ms** | roll back |
| Correctness | share of v2 requests whose own answer passed the validator; a fallback counts as a failure (dashboard tile 4; `correct_pct`) | ≥ 99% | roll back |
| Cost | model cost per v2 request from logged tokens × Vertex AI price (`model_cost_per_request_usd`), compared with v1 and the budget | **Y = $0.002 per request** | hold the step or roll back |

Why these values:
- **X = 4,000 ms**: about 2× the measured v2 p95 (2,069 ms), so normal variation and
  cold starts do not trip it, and well below the 10 s agent deadline, so a v2 that
  starts to slow down is rolled back before its requests begin to fall back.
- **Y = $0.002**: about 2.4× the measured cost per v2 request ($0.00084), so it
  tolerates longer histories, and it catches a real regression: a pricier model or
  more thinking (`gemini-3.8-flash` with default thinking measured $0.004-0.007).

### 10% baseline (2026-11-21, Cloud Run, `gemini-3.5-flash-lite`, thinking LOW, 10 s deadline)

`deploy/canary.sh 10`, `loadtest.py --duration 180 --concurrency 4`, `deploy/report.sh 5`, then `deploy/canary.sh 0`.

| Version | Requests | Share | Errors | p95 | Correct | Fallbacks | Cost per request |
| --- | --- | --- | --- | --- | --- | --- | --- |
| v1 (rules) | 2,454 | 90.8% | 0% | 79 ms | 100% | 0 | $0 |
| v2 (agent) | 248 | 9.2% | 0% | 2,069 ms | 100% | 0 | $0.00084 (1,337 in / 177 out tokens) |

An earlier 10% baseline with `gemini-3.8-flash` failed the correctness criterion
(62% correct, 34 of 90 fell back, mostly `504 DEADLINE_EXCEEDED` from Gemini); that is
why v2 now uses `gemini-3.5-flash-lite` (comparison in `docs/phase-guide.md`).

## Steps

Same load at every step: `python loadtest/loadtest.py --catalog-url $CATALOG_URL --reco-url $RECO_URL --duration 300 --concurrency 4`.

| Step | Command | Then |
| --- | --- | --- |
| 0. v2 deployed with no traffic | `deploy/04_deploy_v2.sh` | try v2 on its own tag URL |
| 1. 10% | `deploy/canary.sh 10` | load 5 min → `deploy/report.sh 6` → compare with the table |
| 2. 25% | `deploy/canary.sh 25` | same |
| 3. 50% | `deploy/canary.sh 50` | same |
| 4. 100% | `deploy/canary.sh 100` | v2 serves everyone |
| Rollback, at any step | `deploy/canary.sh 0` | everything back to v1 within seconds |

## Rollback demo (required in D4)

For the live demo at D4 use [`docs/demo-plan.md`](demo-plan.md): the broken v2 is deployed
beforehand under its own tag `faulty-v2` (`FAULT_MODE=invalid_ids V2_TAG=faulty-v2 deploy/04_deploy_v2.sh`),
so during the talk `deploy/canary.sh 25 faulty-v2` and `deploy/canary.sh 0` only move traffic.
The steps below are the original version, which rebuilds v2 twice (a few minutes each).

1. Promote to 10%, show the dashboard healthy.
2. Inject a fault into v2: `FAULT_MODE=invalid_ids deploy/04_deploy_v2.sh`, then `deploy/canary.sh 25`.
3. Load for 3 minutes; `deploy/report.sh 4` shows v2 `correct_pct` near 0 while
   clients still see correct answers (the fallback protects them).
4. The correctness threshold is violated → `deploy/canary.sh 0`.
5. Fix: `FAULT_MODE=none deploy/04_deploy_v2.sh`, and restart at 10%.

Rehearsed locally on 2026-10-27 with the scripted stand-in model: at 10%, v2 was
100% valid; at 25% with `invalid_ids`, v2 was 0% valid (718 of 718 fell back)
while the load generator still measured 100% correct answers and 0 errors. That
is why error rate alone is not enough (Inference as a Utility, slide 15).

Repeated on 2026-10-29 **in Docker** (`docker compose`, 4 containers, 40 s of
load per step, 4 threads):

| Step | v2 share | v2 correct | v2 fallbacks | v2 p95 | clients: errors / correct |
| --- | --- | --- | --- | --- | --- |
| 10%, healthy | 10.2% of 9063 | 100% | 0 | 27.8 ms | 0% / 100% |
| 25%, `FAULT_MODE=invalid_ids` | 24.4% of 8198 | **0%** | **1997** | 29.2 ms | 0% / 100% |
| 0% (rollback) | 0 of 9196 | n/a | n/a | n/a | 0% / 100% |

Deadline check: with `FAULT_MODE=slow`, v2 answered in 8.0 s with
`source: fallback`, `valid: false`, `reason: agent timed out after 8.0s`.

## Cloud results, first canary (2026-11-21, Cloud Run, `gemini-3.5-flash-lite`, 180 s of load per step, 4 threads)

Per-version numbers from Cloud Logging for each step's window (times from `canary-history.log`);
client numbers from the load test's `--out` files.

| Step | v2 share | v2 correct | v2 fallbacks (reasons) | v2 p95 | v2 cost/req | clients: errors / correct | Verdict against the criteria |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10% (baseline, 03:01 local) | 9.2% of 2,702 | 100% | 0 | 2,069 ms | $0.00084 | 0% / 100% | pass; thresholds set |
| 10% | 9.7% of 2,474 | 99.58% | 1 (504) | 2,915 ms | $0.00084 | 0% / 100% | **pass** |
| 25% | 23.5% of 1,138 | **94.76%** | 14 (13 × 504, 1 missing reason) | **4,984 ms** | $0.00080 | 0% / 100% | **fail: should have rolled back** |
| 50% | 49.3% of 692 | **98.83%** | 4 (504) | 2,869 ms | $0.00084 | 0% / 100% | **fail** (correctness just under 99%) |
| 100% | 100% of 324 | **97.84%** | 7 (504) | **4,874 ms** | $0.00083 | 0% / 100% | **fail → rolled back** |
| 25%, `FAULT_MODE=invalid_ids` (rollback demo) | 25.4% of 1,112 | **0%** | **282** (injected; 2 × 504) | 3,423 ms | $0.00083 | **0% / 100%** | **fail → rolled back** (`canary.sh 0`) |

Findings:
- Almost every real v2 failure is `504 DEADLINE_EXCEEDED` from Gemini: an occasional call
  that hangs for 8-9 s, between about 0.4% and 5% of v2 requests depending on the step.
  Our code is not the cause; the deadline and fallback handled every one of them.
- The clients saw 0 errors and 100% correct answers at **every** step, including the
  broken ones. The promotion past 25% was a procedure error: the decision must be made
  from `deploy/report.sh` (in-service `correct_pct`, p95), not from the load test's
  client view. This is the project's main lesson, seen in practice.
- The rollback demo reproduces the local rehearsal in the cloud: a completely broken v2
  was invisible to clients and visible only through the service's own `valid` field.

## Cloud results, second canary: by the book, with the retry fix (2026-11-21/22)

Change since the first canary: one Gemini call is cut off after 4 s (`GEMINI_CALL_TIMEOUT_SECONDS`)
and retried once (`GEMINI_CALL_RETRIES`) if at least 2 s remain before the 10 s deadline; new
log field `model_retries`. New 10% baseline: v2 99.12% correct, p95 2,775 ms; X = 4,000 ms and
Y = $0.002 kept and confirmed **before** this canary. Each step was promoted only after its
`deploy/report.sh` v2 section passed all four criteria.

| Step | v2 share | v2 correct | v2 fallbacks | v2 p95 | v2 cost/req | clients: errors / correct (p95) | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10% | 10.0% (252 v2 req) | **99.6%** | 1 | 2,177 ms | $0.00084 | 0% / 100% (1,829 ms) | **pass → promote** |
| 25% | 24.5% (350 v2 req) | **100%** | 0 | 2,011 ms | $0.00084 | 0% / 100% (1,851 ms) | **pass → promote** |
| 50% | 50.7% (372 v2 req) | **100%** | 0 | 2,050 ms | $0.00085 | 0% / 100% (2,024 ms) | **pass → promote** |
| 100% | 100% (222 v2 req) | **85.59%** | **32** | **6,431 ms** | $0.00072 | 0% / 100% (6,454 ms) | **fail → rolled back** (`canary.sh 0`) |

What happened at 100% (Cloud Logging, 00:10-00:14 UTC):
- **32 failures:** 30 × `504 DEADLINE_EXCEEDED` where the retry also hung, 1 × `500 INTERNAL`
  after a retry, and 1 × **`429 RESOURCE_EXHAUSTED`** (Gemini refusing the call for capacity).
- **51 more requests were saved by the retry** (46 needed 1 retry, 5 needed 2), so **83 of 222 v2
  requests (37%) hit at least one hanging Gemini call**, against about 0-5% at 10-50%.
- v2 handled *fewer* requests per minute at 100% (~70) than at 50% (~124), so it is not the raw
  request rate. What changes at 100% is that all 4 load threads wait on Gemini at all times:
  about 4 agent loops (and their retries) are always in flight. Together with the 429, this points
  to **Gemini's shared capacity throttling us under sustained concurrent load** (Vertex AI
  pay-as-you-go has no reserved capacity), with retries adding load at the worst moment. This is
  our best explanation from the evidence, not a confirmed cause.

Outcome: **v2 meets every criterion up to 50% of traffic and is rolled back at 100%.** The
canary did its job twice: it promoted step by step on in-service measurements, stopped before
full promotion, and clients saw 0 errors and 100% correct answers throughout (the fallback).
Options beyond this project: reserved model capacity (Vertex AI Provisioned Throughput), a cap
on concurrent agent loops per instance, or keeping v2 at a partial share.

## Extra runs after the canary (2026-11-26, 75% and 100%)

These two runs are **not part of the official canary**: they were made five days after it, 75% is
not one of the runbook steps, and they did not follow the 10 → 25 → 50 → 100 sequence. Same
healthy v2 revision (`00021`), same load (180 s, 4 threads), same criteria. Per-version numbers
from Cloud Logging; client numbers from `step-75.json` and `step2-100.json`.

| Run | v2 requests | v2 correct | v2 fallbacks | v2 requests retried | v2 p95 | v2 cost/req | clients: errors / correct (p95) | Against the criteria |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 75% (22:33-22:36 UTC) | 363 (75.6% of 480) | 100% | 0 | 5 (1.4%) | 2,456 ms | $0.00085 | 0% / 100% (2,312 ms) | passes all 4 |
| 100% (22:41-22:44 UTC) | 393 (100%) | 100% | 0 | 7 (1.8%) | 2,187 ms | $0.00085 | 0% / 100% (2,253 ms) | passes all 4 |

What this changes: the same v2 that failed at 100% on 2026-11-22 (85.59% correct, p95 6,431 ms,
37% of requests hitting a hanging call) passed at 100% on 2026-11-26 with 1.8% retried. So the
earlier failure was not a fixed limit of v2 at full traffic. It is **consistent with** Gemini's
shared capacity varying over time, which these runs do not prove. One passing run does not show
that 100% would pass reliably.

## Facade test in the cloud (2026-12-03)

Checks the contract's claim that one public URL serves both versions with the same contract
(`docs/facade-test.md`, `scripts/check_facade.py`). Same revisions as above (v1 `00002`,
v2 `00021`); 3 warm-up calls on the `agent-v2` tag URL (all 200, about 2 s each), outside the count.

| Split | Client side (public URL, `limit=3`) | Behind the facade (`report.sh step`) |
| --- | --- | --- |
| 50/50 (21:24 UTC) | 40 requests: all 200, 0 contract violations, 1 JSON shape | v1 15, v2 25; both 100% correct, 0 fallbacks; p95 v1 139 ms, v2 1,945 ms; v2 $0.00067/req |
| 0 (control, 21:28 UTC) | 10 requests: all 200, 0 violations, same JSON shape | v1 10, v2 0 |

Result: **passes**. Both versions answered through the same URL, and every answer matched
`openapi.yaml` with the same fields. Each request is routed on its own, so 25 of 40 to v2 is
within the expected range. A client needs no change, but the versions are not indistinguishable:
v2 is about 14 times slower at p95 and writes its own reasons.
