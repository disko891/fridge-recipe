# 문장에서 재료를 찾아 "있는 재료"와 "뺄 재료"로 나누는 규칙 (AI를 쓰지 않음)
import re

# 같은 재료를 부르는 다른 이름 → 레시피에 적는 표준 이름
ALIASES = {
    "달걀": "계란", "파": "대파", "쪽파": "대파", "참치": "참치캔", "호박": "애호박",
    "쇠고기": "소고기", "돼지": "돼지고기", "유당": "우유", "한우": "소고기", "삼겹살": "돼지고기", "목살": "돼지고기",
    "닭": "닭고기", "닭가슴살": "닭고기", "파스타면": "스파게티면", "국수": "소면",
    "라면": "라면사리", "떡볶이": "떡", "떡볶이떡": "떡", "떡국떡": "떡", "스팸": "햄",
    "빵": "식빵", "우동": "우동면", "옥수수": "옥수수콘", "고등어": "고등어캔", "명태": "북어", "황태": "북어",
    "상추": "양상추", "양송이": "버섯", "표고": "버섯", "팽이버섯": "버섯",
}

# 여러 재료를 한꺼번에 부르는 말
GROUPS = {
    "고기": ["돼지고기", "소고기", "닭고기", "햄", "소시지", "베이컨"],
    "육류": ["돼지고기", "소고기", "닭고기", "햄", "소시지", "베이컨"],
    "해산물": ["새우", "오징어", "참치캔", "어묵", "새우젓", "멸치육수"],
    "해물": ["새우", "오징어", "참치캔", "어묵", "새우젓", "멸치육수"],
    "생선": ["참치캔", "어묵", "멸치육수"],
    "갑각류": ["새우", "새우젓"],
    "유제품": ["우유", "버터"],
    "밀가루": ["부침가루", "소면", "라면사리", "스파게티면", "어묵", "카레가루"],
}

# 뺄 때 함께 빼야 하는 재료
EXCLUDE_ALSO = {
    "토마토": ["케첩"], "새우": ["새우젓"], "계란": ["마요네즈", "식빵"], "우유": ["버터", "식빵"],  # 파는 식빵에는 우유나 계란이 든 것이 많음
    "돼지고기": ["햄", "소시지", "베이컨"],
}

NEGATIVE = r"알레르기|알러지|빼고|빼줘|빼 줘|빼주|제외|없이|없는|없어|없고|없음|말고|못 ?먹|안 ?먹|싫"
POSITIVE = r"밖에 ?없|뿐|있|남았|남은|넣"
NOT_SPICY = r"안 ?매[운콤]|안 ?맵|맵지 ?않|매운 ?(거|것|건|음식)?[은는을를]? ?(못|빼|말고|싫|안)|맵찔"
# 한 글자 재료(김, 무, 떡 등)는 뒤에 조사나 빈칸이 올 때만 재료로 봄 ("너무", "김밥" 오인 방지)
PARTICLE = r"(?=이랑|랑|하고|과|와|이|가|은|는|을|를|도|만|로|으로|밖에|[\s,.·!?]|$)"


def _pattern(known):
    words = set(known) | set(ALIASES) | set(GROUPS) | set(WIDE)  # WIDE: "콩 알레르기"처럼 재료 칸에 없는 말도 찾음
    parts = []
    for w in sorted(words, key=len, reverse=True):
        parts.append(rf"(?<![가-힣]){w}{PARTICLE}" if len(w) == 1 else re.escape(w))
    return re.compile("|".join(parts))


def expand_exclude(names):
    """뺄 재료 이름을 실제로 걸러야 할 재료 전체로 넓힘"""
    result = set()
    for name in names:
        name = ALIASES.get(name, name)
        for item in GROUPS.get(name, [name]):
            result.add(item)
            result.update(EXCLUDE_ALSO.get(item, []))
    return result


def parse(message, known):
    """문장 → (있는 재료, 뺄 재료, 안 매운 것만 원하는지, 검색에 쓸 문장)
    검색에 쓸 문장에서는 "계란 빼고" 같은 부분을 지움 (남겨 두면 계란 요리와 가깝다고 계산됨)"""
    not_spicy = bool(re.search(NOT_SPICY, message))
    text = re.sub(NOT_SPICY, " ", message)
    have, exclude, pending = [], [], []
    first, cut = None, []  # 지울 부분의 시작 위치, 지울 구간들
    token = re.compile(f"(?P<pos>{POSITIVE})|(?P<neg>{NEGATIVE})|(?P<item>{_pattern(known).pattern})")
    for m in token.finditer(text):
        if m.group("item"):
            first = m.start() if first is None else first
            pending.append(ALIASES.get(m.group("item"), m.group("item")))
        elif m.group("neg"):
            exclude += pending
            if pending:
                cut.append((first, m.end()))
            first, pending = None, []
        else:
            have += pending
            first, pending = None, []
    have += pending  # 뒤에 아무 말이 없으면 있는 재료로 봄
    have = [x for x in dict.fromkeys(have) if x not in exclude]
    for begin, end in reversed(cut):
        text = text[:begin] + " " + text[end:]
    search = " ".join((("담백한 " if not_spicy else "") + text).split())
    return have, list(dict.fromkeys(exclude)), not_spicy, search or message


# ── AI 제안(/api/suggest)에만 쓰는 규칙 ─────────────
# AI는 저장된 레시피에 없는 재료도 쓰므로, 묶음에 들어가는 재료를 더 넓게 적어 둠
SEAFOOD = ["새우", "오징어", "참치", "어묵", "젓갈", "새우젓", "액젓", "멸치", "생선", "고등어", "연어", "갈치",
           "명태", "동태", "북어", "황태", "대구살", "문어", "낙지", "쭈꾸미", "주꾸미", "조개", "바지락", "홍합",
           "꼬막", "전복", "꽃게", "게살", "맛살", "랍스터", "가리비", "명란", "가쓰오", "크래미", "해물", "해산물", "굴소스"]
MEAT = ["돼지", "소고기", "쇠고기", "닭", "오리고기", "양고기", "햄", "소시지", "베이컨", "스팸", "삼겹살", "목살",
        "갈비", "차돌", "육수", "사골", "고기", "미트볼",
        "치킨", "제육", "순대"]
WIDE = {
    "고기": MEAT, "육류": MEAT, "해산물": SEAFOOD, "해물": SEAFOOD, "생선": [x for x in SEAFOOD if x not in ("새우", "새우젓")],
    "갑각류": ["새우", "꽃게", "게살", "랍스터", "새우젓"],
    "유제품": ["우유", "버터", "치즈", "크림", "요거트", "요구르트", "분유"],
    "밀가루": ["밀가루", "부침가루", "튀김가루", "빵", "소면", "국수", "라면", "스파게티", "파스타", "우동", "칼국수",
             "만두", "수제비", "어묵", "카레가루", "식빵", "또띠아"],
    "견과류": ["땅콩", "호두", "잣", "아몬드", "캐슈", "피스타치오", "견과"],
    "조개류": ["조개", "바지락", "홍합", "꼬막", "전복", "가리비", "굴소스"],
    "계란": ["계란", "달걀", "마요네즈", "메추리알", "에그"], "우유": ["우유", "버터", "치즈", "크림", "요거트", "요구르트", "분유"],
    "돼지고기": ["돼지", "햄", "소시지", "베이컨", "스팸", "삼겹살", "목살", "제육", "순대"], "소고기": ["소고기", "쇠고기", "한우", "차돌", "사골"],
    "닭고기": ["닭", "치킨"], "새우": ["새우"], "참치캔": ["참치"], "대파": ["대파", "쪽파", "파"], "버섯": ["버섯", "표고", "양송이"],
    "밀": ["밀가루", "부침가루", "튀김가루", "빵", "소면", "국수", "라면", "스파게티", "파스타", "우동", "만두", "수제비", "어묵", "식빵", "또띠아"],
    "게": ["꽃게", "게살", "맛살"], "유당": ["우유", "치즈", "크림", "요거트", "요구르트", "분유"],
    "땅콩": ["땅콩"], "조개": ["조개", "바지락", "홍합", "꼬막", "전복", "가리비", "굴소스"],
    "참깨": ["참깨", "깨", "참기름"], "깨": ["참깨", "깨", "참기름"], "토마토": ["토마토", "케첩"],
}
WIDE["콩"] = WIDE["대두"] = ["콩", "콩나물", "두부", "유부", "된장", "간장", "고추장", "쌈장", "춘장", "청국장", "두유", "라면스프", "굴소스"]
WIDE["글루텐"] = WIDE["밀"]
SPICY = ["고추", "청양", "고춧", "불닭", "핫소스", "칠리", "스리라차", "두반장", "마라", "라면스프"]
# "땅콩 알레르기"처럼 저장된 레시피에 없는 재료도 뺄 재료로 찾을 때 건너뛸 말
SKIP_WORDS = {"거", "것", "건", "걸", "음식", "요리", "재료", "다른", "그거", "이거", "저는", "나는", "제가", "내가",
              "시간", "아무것", "반찬", "국물", "간식", "밥맛", "입맛", "좀", "진짜", "정말", "너무", "많이", "잘", "다", "더", "저", "나", "는데", "은데", "불", "완전",
              "어", "고", "음", "어요", "어서", "으니", "으니까", "지만", "아", "은", "는"}
TAIL = r"(이랑|랑|하고|이나|(?<!나)나|과|와|은|는|이|가|을|를|도|만|의)$"


def parse_unknown(message, known):
    """저장된 레시피에 없는 재료 중 "빼고, 알레르기, 싫어" 바로 앞에 적힌 것을 찾음"""
    text = re.sub(NOT_SPICY, " ", message)
    vocab = set(known) | set(ALIASES) | set(GROUPS)
    found, start = [], 0
    for m in re.finditer(f"(?P<pos>{POSITIVE})|(?P<neg>{NEGATIVE})|[.!?]", text):
        if m.group("neg"):
            words = re.findall(r"[가-힣]+,?", text[start:m.start()])
            for i, word in enumerate(reversed(words)):
                # 맨 뒤의 말, 그리고 "땅콩이랑 호두"처럼 이어 적은 앞의 말까지만 봄
                if i and not re.search(r"(이랑|랑|하고|과|와|나|,)$", word):
                    break
                word = word.rstrip(",")
                name = word if word in vocab else re.sub(TAIL, "", word)
                if name and name not in SKIP_WORDS and name not in vocab:
                    found.append(name)
        start = m.end()
    return list(dict.fromkeys(found))


def contains(text, word):
    """text 안에 재료 word가 있는지. 한 글자 재료는 낱말 전체가 같을 때만 있다고 봄 ("파프리카"와 "파" 구분)"""
    if len(word) == 1:
        return word in [re.sub(TAIL, "", w) if len(w) > 1 else w for w in re.findall(r"[가-힣]+", text)]
    return word in text.replace(" ", "")


def violations(recipe, exclude, not_spicy):
    """AI가 쓴 레시피에서 빼기로 한 재료와 매운 재료를 찾음. 비어 있으면 통과"""
    texts = [recipe["name"], *recipe["ingredients"], *recipe["seasonings"], *recipe["steps"]]
    banned = set(SPICY) if not_spicy else set()
    for name in exclude:
        banned |= {name} | set(WIDE.get(name, [])) | expand_exclude([name])
        banned |= {k for k, v in ALIASES.items() if v == name}
    return sorted(w for w in banned if any(contains(t, w) for t in texts))


def hidden(recipe, exclude, not_spicy):
    """저장된 레시피의 재료 칸에서, GROUPS에 적지 않은 이름까지 넓게 찾음 (사용자 제안으로 새 재료가 들어오므로 필요)"""
    # GROUPS에 있는 재료는 이미 정확히 걸렀으므로 뺌 (멸치육수를 고기 육수로 잘못 보지 않게)
    grouped = {x for group in GROUPS.values() for x in group}
    items = recipe["ingredients"] + recipe["seasonings"]
    exact = [x for x in exclude if x in GROUPS]
    other = [x for x in exclude if x not in GROUPS]  # "밀"처럼 GROUPS에 없는 말은 모든 재료를 봄
    def find(names, foods, mild):
        return violations({"name": "", "ingredients": foods, "seasonings": [], "steps": []}, names, mild)
    return find(exact, [x for x in items if x not in grouped], not_spicy) + find(other, items, not_spicy)


# ── 사용자의 레시피 제안을 관리자가 볼 때 쓰는 규칙 ─────
def check_proposal(p, recipes):
    """제안에서 관리자가 확인할 점을 찾음. 결정은 사람이 함"""
    known = {x for r in recipes for x in r["ingredients"] + r["seasonings"]}
    written = p["ingredients"] + p["seasonings"]
    checks = []
    if p["name"].replace(" ", "") in {r["name"].replace(" ", "") for r in recipes}:
        checks.append("같은 이름의 레시피가 이미 있습니다.")
    # 만드는 법에는 있는데 재료 칸에 없는 것. 한 글자 재료는 잘못 찾기 쉬워 뺌
    steps = " ".join(p["steps"])
    missing = [x for x in sorted(known | set(ALIASES), key=len, reverse=True) if len(x) > 1 and contains(steps, x)
               and not any(ALIASES.get(x, x) in w.replace(" ", "") or w in x for w in written)]
    missing = [x for x in missing if not any(x != y and x in y for y in missing)]
    if missing:
        checks.append(f"만드는 법에 나오지만 재료 칸에 없습니다: {', '.join(sorted(missing))}")
    new = [x for x in written if x not in known]
    if new:
        checks.append(f"우리 레시피에 처음 나오는 재료입니다. 이름이 맞는지, 뺄 때 걸러지는지 확인하세요: {', '.join(new)}")
    if any(contains(t, w) for t in written + p["steps"] for w in SPICY):
        checks.append("매운 재료가 있습니다. 매운 요리면 특징에 '매콤한'을 넣으세요.")
    return checks
