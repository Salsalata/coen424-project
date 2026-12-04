# Testing the facade in the cloud

The contract says: *"A traffic-splitting facade decides which version answers; clients
need no change."* This test checks both halves on the live Cloud Run services.

| Claim | Evidence |
| --- | --- |
| The facade decides which version answers | One public URL; the service logs show both v1 and v2 answered |
| A client gets the same contract from either | Every response is a 200, matches `openapi.yaml` and has the same JSON fields |

**Time:** about 5 minutes. **Cost:** about 20 Gemini calls, roughly $0.02.
**Tell the project owner before running it.** It only reads data (no events are written).

## Before start

- Your gcloud account has access to the project (`roles/editor` is enough for these steps).
- Nobody else is sending traffic or running `canary.sh` at the same time.

## Steps

All commands run from the repo root, in the same terminal.

### 1. Set up

```bash
cd "/Users/moses/Desktop/COEN 424/coen424-project"
pip install -r requirements-dev.txt
source deploy/config.sh
RECO=$(gcloud run services describe "$RECO_SERVICE" --region "$REGION" --format='value(status.url)')
echo "$RECO"
```

Expect: an `https://...run.app` URL. If the line is empty, stop and fix this first.

### 2. Wake v2 (avoids a slow first request)

```bash
V2_URL=$(echo "$RECO" | sed 's#https://#https://agent-v2---#')
for i in 1 2 3; do
  curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" "$V2_URL/api/v1/users/facade-check/recommendations?limit=3"
done
```

Expect: three `200`. The first may take about 10 s.

### 3. Split the traffic 50/50

```bash
deploy/canary.sh 50
```

Expect: `rules-v1` 50%, `agent-v2` 50%.

### 4. Act as a client

```bash
python3 scripts/check_facade.py "$RECO" 40
```

Expect:

```
requests: 40  statuses: {200}  contract violations: 0  different JSON shapes: 1
  body keys: ('items', 'total', 'userId')  item keys: ('category', 'name', 'productId', 'reason')
PASS
```

### 5. Look behind the facade

```bash
sleep 30
deploy/report.sh step
```

Expect:

- `requests_total` is 40 (the warm-ups are excluded: `step` counts from the last `canary.sh`).
- `v1.requests` and `v2.requests` are both above 0 and add up to 40.
- `v2.requests` is roughly 14 to 26. Each request is routed separately, so it is rarely exactly 20.

### 6. Control run: everything on v1

```bash
deploy/canary.sh 0
python3 scripts/check_facade.py "$RECO" 10
sleep 30
deploy/report.sh step
```

Expect: `PASS` with the same JSON fields, and a report showing 10 requests for v1, 0 for v2.

**Check the last traffic table shows `rules-v1` at 100% before you leave.**

## Pass or fail

The test passes if step 4 prints `PASS`, step 5 shows both versions, and step 6 shows only v1.

| What you see | Meaning | Do |
| --- | --- | --- |
| `ModuleNotFoundError` | Step 1's install used another Python | `python3 -m pip install -r requirements-dev.txt` |
| `No such file: openapi.yaml` | Not in the repo root | `cd` to the root |
| Report shows 0 or fewer than expected | Logs arrive late | Wait 30 s, run `deploy/report.sh step` again |
| Report shows more than expected | Someone else sent traffic | Repeat from step 3 |
| v2 `correct_pct` below 100 | A v2 request fell back to v1's rules | The client check still counts: record it as a v2 fallback |
| `FAIL` or a Python error in step 4 | A client received an error or another shape | Run `deploy/canary.sh 0`, keep the output |

## What this does and does not prove

It proves that a client needs no change whichever version answers. It does **not** prove
that the two are indistinguishable: v2 is slower (about 2 s against 80 ms) and words its
reasons more freely than v1's templates. Which is the information known only to us and distinguishable to the client.

## Result (2026-12-03)

Passed. 50/50: 40 requests, all 200, 0 contract violations, one JSON shape; v1 answered 15
and v2 25, both 100% correct. Control at 0: 10 requests, all v1. Full numbers in
`docs/canary-runbook.md`.

## Record the result

Save the output of steps 4 and 5, and add a row to the command log in `docs/phase-guide.md`.
