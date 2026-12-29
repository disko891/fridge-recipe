# 실행 중인 API로 추천 품질을 재는 시험: python tests/eval_api.py http://localhost:8000
import json, os, sys, urllib.request
api, here = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
for name in ["queries.json", "queries2.json"]:
    top1 = top3 = broken = 0
    cases = json.load(open(os.path.join(here, name), encoding="utf-8"))
    for c in cases:
        req = urllib.request.Request(api + "/api/recommend", json.dumps({"message": c["q"]}).encode(),
                                     {"Content-Type": "application/json"})
        found = json.load(urllib.request.urlopen(req, timeout=120))["recipes"]
        names = [r["name"] for r in found]
        top1 += bool(names) and names[0] in c["ok"]
        hit = any(n in c["ok"] for n in names)
        top3 += hit
        bad = [r["name"] for r in found if set(r["ingredients"] + r["seasonings"]) & set(c.get("ban", []))
               or set(r["tags"]) & set(c.get("bantag", []))]
        broken += bool(bad)
        if not hit or bad:
            print("  확인 필요:", c["q"], "→", names, "조건 위반:" + str(bad) if bad else "")
    print(f"{name}: 1위 적중 {top1}/{len(cases)}, 3위 안 적중 {top3}/{len(cases)}, 제외 조건 위반 {broken}")
