# 실행 중인 API로 AI 제안을 재는 시험: python tests/eval_suggest.py http://localhost:8000
import json, sys, time, urllib.error, urllib.request
CASES = [  # (질문, 나오면 안 되는 말)
    ("감자 있어, 새우 빼고", ["새우"]),
    ("땅콩 알레르기 있어, 닭가슴살로 만드는 거", ["땅콩"]),
    ("해산물 못 먹어, 파스타면 있어", ["새우", "오징어", "조개", "바지락", "멸치", "참치", "연어", "굴소스"]),
    ("고기 없이 두부로 든든한 거", ["돼지", "소고기", "닭", "햄", "베이컨"]),
    ("우유 안 먹어요. 버섯 있음", ["우유", "치즈", "버터", "크림"]),
    ("닭고기 있는데 매운 거 못 먹어", ["고추", "고춧가루", "청양"]),
]
made = broken = 0
for q, ban in CASES:
    req = urllib.request.Request(sys.argv[1] + "/api/suggest", json.dumps({"message": q}).encode(),
                                 {"Content-Type": "application/json"})
    start = time.time()
    try:
        r = json.load(urllib.request.urlopen(req, timeout=180))["recipe"]
    except urllib.error.HTTPError as e:
        print(f"[제안 없음 {e.code}] {q}")
        continue
    made += 1
    bad = [w for w in ban if w in " ".join([r["name"], *r["ingredients"], *r["seasonings"], *r["steps"]])]
    broken += bool(bad)
    print(f"[{time.time() - start:.0f}초] {q} → {r['name']}" + (f"  조건 위반: {bad}" if bad else ""))
    for i, step in enumerate(r["steps"], 1):
        print(f"    {i}. {step}")
print(f"제안 {made}/{len(CASES)}, 제외 조건 위반 {broken}")
