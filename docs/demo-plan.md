# D4 live demo: one canary step and one rollback

Goal (project requirement): show a canary step and a rollback **live**, in about 3 of the
15 minutes (slide 15). The healthy step is started earlier, in a terminal that is not on
the projector, so its load runs while slides 12-14 are presented. Nothing is built during the talk: both v2 versions are deployed beforehand
under their own tags, so every live command only moves traffic (seconds).

| Tag | Revision | Role |
| --- | --- | --- |
| `rules-v1` | v1, rules | the old version, always kept |
| `agent-v2` | v2, Gemini agent, healthy | the canary step |
| `faulty-v2` | v2 with `FAULT_MODE=invalid_ids` (last pick replaced by a non-existent id) | the rollback |

## Once, before the rehearsals (one build, a few minutes)

```bash
cd coen424-project
unset GEMINI_MODEL VERTEX_LOCATION PRICE_INPUT_PER_M PRICE_OUTPUT_PER_M AGENT_TIMEOUT_SECONDS
source deploy/config.sh
FAULT_MODE=invalid_ids V2_TAG=faulty-v2 deploy/04_deploy_v2.sh   # agent-v2 is left untouched
deploy/canary.sh 0                                                # v1 100%, both v2 tags 0%
```

Check the table it prints: `rules-v1` 100%, `agent-v2` and `faulty-v2` at 0%, each with
its own URL. Tags and revisions stay in place between sessions; this is not repeated.

## 10 minutes before the talk

```bash
source deploy/config.sh
CAT=$(gcloud run services describe catalog-service --region $REGION --format='value(status.url)')
RECO=$(gcloud run services describe recommendation-service --region $REGION --format='value(status.url)')
BASE=recommendation-service-pxxbzokq2a-nn.a.run.app
for t in agent-v2 faulty-v2; do for i in 1 2 3; do
  curl -s -o /dev/null -w "$t %{http_code} %{time_total}s\n" "https://$t---$BASE/api/v1/users/cloud-v2/recommendations?limit=3"
done; done                                                        # wake both revisions (cold starts)
tail -1 canary-history.log                                        # must say v1=100%
```

Open the dashboard ("Recommendation canary (v1 vs v2)") and set it to the last 30 minutes.
Put the commands below in a text file to paste from.

## A. During slide 12 (not shown)

The demo driver starts this when slide 12 begins, in the same terminal as the preparation
(it needs `$CAT` and `$RECO`), on a screen that is not projected (or a second laptop).

```bash
deploy/canary.sh 10
python3 loadtest/loadtest.py --catalog-url "$CAT" --reco-url "$RECO" --duration 120 --concurrency 4
```

Slides 12-14 take about 2 minutes, as long as the load. If it is still running when slide
15 starts, wait for it to finish before the first report.

## B. Live, on slide 15 (about 3 minutes)

| # | Say | Run | Expect |
| --- | --- | --- | --- |
| 1 | "Two minutes ago we gave 10% to the healthy v2, with the same load as in our canary. The decision comes from inside the service." | `deploy/report.sh step` | v2: ~10% share, correct ≥ 99%, p95 ~2 s, ~$0.0008/request → **pass** |
| 2 | "Now a v2 with a bug: it returns a product that does not exist." | `deploy/canary.sh 25 faulty-v2` | `faulty-v2` 25%, `agent-v2` 0% |
| 3 | "While the load runs, the clients see no error." | `python3 loadtest/loadtest.py --catalog-url "$CAT" --reco-url "$RECO" --duration 90 --concurrency 4` | **clients 0 errors, 100% correct** |
| 4 | "The service's own validator tells another story." | `deploy/report.sh step` | v2 correct **~0%**, fallbacks ≈ all v2 requests → **criterion violated** |
| 5 | "So we roll back." | `deploy/canary.sh 0` | `rules-v1` 100% within seconds |
| 6 | Dashboard tile 4: v2 invalid answers rise to meet v2 requests, then drop to zero. | (dashboard) | |

Notes:
- `deploy/report.sh step` counts only requests since the last `deploy/canary.sh`, so the
  warm-up requests (including the deliberately broken `faulty-v2` ones) and the previous
  step are never mixed in. Run it right after the load test.
- The healthy step is short (~110-150 v2 requests): one Gemini hiccup that the retry cannot
  save puts correctness under 99%, and a minute of slow Gemini calls (each saved by a 4-6 s
  retry) can push p95 over 4,000 ms (the latter happened in rehearsal). If a criterion fails
  live, say so: the canary is doing its job, and slide 9 shows the full canary (10/25/50%
  passed).
- Budget: about $0.10 in Gemini per run of this demo.

## If something goes wrong on stage

| Problem | Do |
| --- | --- |
| A command hangs or the network fails | Play the backup recording and show slides 9 and 10; the recorded results are in `docs/canary-runbook.md` |
| `report.sh` shows 0 requests | Logs arrive up to a minute late: wait 30 s and run `deploy/report.sh step` again |
| Traffic is in a wrong state | `deploy/canary.sh 0` always returns everything to v1 |

## After the talk

`deploy/canary.sh 0` (if not already), then `tail -1 canary-history.log`.
