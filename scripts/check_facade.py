"""Send N requests to ONE public URL; check a client sees the same contract every time.

    python3 scripts/check_facade.py <base URL> <number of requests>

Run from the repo root (it reads openapi.yaml). Which version answered is only in
the service logs: use deploy/report.sh step or scripts/split_report.py.
"""
import sys

import requests
import yaml
from jsonschema import Draft4Validator

base, n = sys.argv[1].rstrip("/"), int(sys.argv[2])
spec = yaml.safe_load(open("openapi.yaml"))
validator = Draft4Validator({"$ref": "#/components/schemas/RecommendationList",
                             "components": spec["components"]})
statuses, shapes, bad = set(), set(), 0
for _ in range(n):
    r = requests.get(f"{base}/api/v1/users/facade-check/recommendations?limit=3", timeout=30)
    statuses.add(r.status_code)
    body = r.json()
    errors = list(validator.iter_errors(body))
    bad += bool(errors) or r.status_code != 200
    shapes.add((tuple(sorted(body)), tuple(sorted({k for i in body.get("items", []) for k in i}))))
print(f"requests: {n}  statuses: {statuses}  contract violations: {bad}  different JSON shapes: {len(shapes)}")
for s in shapes:
    print("  body keys:", s[0], " item keys:", s[1])
ok = statuses == {200} and bad == 0 and len(shapes) == 1
print("PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
