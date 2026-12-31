# 자취 요리 버튼과 레시피 100개 시험: python3 -m pytest tests/test_simple.py -q
import json, os, pathlib
import pytest
os.environ.setdefault("RAYON_NUM_THREADS", "24")  # CPU가 많은 PC에서만 나던 "요리가 빠지는 문제"를 어디서나 확인하려고 Chroma 스레드 수를 고정함
pytest.importorskip("chromadb")
from test_accounts import api, main
from ingredients import SPICY, check_proposal

HERE = os.path.dirname(os.path.abspath(__file__))
RECIPES = json.load(open(os.path.join(HERE, "..", "data", "recipes.json"), encoding="utf-8"))
SIMPLE = {r["name"] for r in RECIPES if "자취생" in r["tags"]}
# 재료 이름을 사람이 하나씩 보고 적은 표. 코드의 묶음 규칙을 베끼지 않고 결과가 맞는지 확인함
CONTAINS = {
    "계란": {"계란", "마요네즈", "식빵"}, "우유": {"우유", "버터", "치즈", "식빵"}, "유제품": {"우유", "버터", "치즈", "식빵"},
    "밀가루": {"부침가루", "소면", "라면사리", "스파게티면", "어묵", "카레가루", "식빵", "우동면", "또띠아"},
    "해산물": {"새우", "새우젓", "오징어", "참치캔", "어묵", "멸치육수", "북어", "고등어캔"},
    "생선": {"참치캔", "어묵", "멸치육수", "북어", "고등어캔"}, "새우": {"새우", "새우젓"},
    "고기": {"돼지고기", "소고기", "닭고기", "햄", "소시지", "베이컨"}, "돼지고기": {"돼지고기", "햄", "소시지", "베이컨"},
    "고등어": {"고등어캔"}, "황태": {"북어"}, "치즈": {"치즈"}, "빵": {"식빵"}, "옥수수": {"옥수수콘"}, "우동": {"우동면"},
    "콩": {"두부", "순두부", "콩나물", "된장", "간장", "국간장", "고추장", "라면스프"}, "대두": {"두부", "순두부", "콩나물", "된장", "간장", "국간장", "고추장", "라면스프"},
    "밀": {"부침가루", "소면", "라면사리", "라면스프", "스파게티면", "어묵", "카레가루", "식빵", "우동면", "또띠아"}, "글루텐": {"부침가루", "소면", "라면사리", "라면스프", "스파게티면", "어묵", "카레가루", "식빵", "우동면", "또띠아"},
    "참깨": {"참기름"}, "토마토": {"토마토", "케첩"}, "돼지": {"돼지고기", "햄", "소시지", "베이컨"}, "유당": {"우유", "버터", "치즈", "식빵"},
    "바나나": {"바나나"}, "숙주": {"숙주"}, "참치": {"참치캔"},
}


@pytest.fixture
def full(api, monkeypatch):
    """레시피 100개를 넣고, AI는 늘 같은 답을 하는 가짜로 바꿈"""
    class FakeAI:
        def run(self, kind, **kwargs):
            if kind == "embed":
                n = len(kwargs["input"]) if isinstance(kwargs["input"], list) else 1
                return {"embeddings": [[1.0, 0.0]] * n}
            raise ValueError("이유는 기본 문장을 씀")
    monkeypatch.setattr(main, "ai", FakeAI())
    monkeypatch.setattr(main, "N_RESULTS", 1000)
    r = api.post("/api/recipes", json=RECIPES, headers={"X-Admin-Token": "admin-token"})
    assert r.status_code == 200 and r.json()["saved"] == 100
    return api


def ask(api, message="아무거나", **kwargs):
    r = api.post("/api/recommend", json={"message": message, **kwargs})
    assert r.status_code == 200
    return r.json()["recipes"]


def names(recipes):
    return {r["name"] for r in recipes}


def test_data_rules():
    assert len(RECIPES) == len({r["id"] for r in RECIPES}) == len({r["name"] for r in RECIPES}) == 100
    for r in RECIPES:
        easy = r["minutes"] <= 20 and len(r["ingredients"]) <= 4 and "오븐" not in " ".join(r["steps"])
        assert easy == ("자취생" in r["tags"]), r["name"]
        if any(w in x for x in r["ingredients"] + r["seasonings"] for w in (*SPICY, "김치")) and r["id"] > "r050":
            assert {"매콤한", "얼큰한"} & set(r["tags"]), r["name"]


def test_steps_use_only_listed_ingredients():
    for r in RECIPES[50:]:
        others = [x for x in RECIPES if x is not r]
        assert not [c for c in check_proposal(r, others) if "재료 칸에 없습니다" in c], r["name"]
        text = " ".join(r["steps"])
        for x in r["ingredients"]:
            assert x.removesuffix("캔").removesuffix("사리").removeprefix("스파게티") in text, (r["name"], x)


def test_simple_only_when_asked(full):
    assert names(ask(full)) == {r["name"] for r in RECIPES}  # 버튼을 누르지 않으면 지금처럼 전체
    assert names(ask(full, simple=True)) == SIMPLE
    assert "김치찌개" not in SIMPLE and "간장계란밥" in SIMPLE


@pytest.mark.parametrize("simple", [False, True])
@pytest.mark.parametrize("word", CONTAINS)
def test_excluded_food_never_appears(full, word, simple):
    pool = [r for r in RECIPES if not simple or r["name"] in SIMPLE]
    safe = {r["name"] for r in pool if not CONTAINS[word] & set(r["ingredients"] + r["seasonings"])}
    for found in (ask(full, exclude=[word], simple=simple), ask(full, f"{word} 빼고 추천해줘", simple=simple)):
        assert names(found) == safe


def test_not_spicy_with_simple(full):
    for r in ask(full, "안 매운 거", simple=True):
        assert "김치" not in r["ingredients"] and not {"고추장", "고춧가루", "라면스프"} & set(r["seasonings"])


def dish(**kwargs):
    return {"name": "두부구이", "desc": "구이", "ingredients": ["두부"], "seasonings": [], "minutes": 10, "steps": ["굽는다"] * 3, **kwargs}


@pytest.mark.parametrize("bad", [{"minutes": 40}, {"ingredients": list("가나다라마")}, {"steps": ["오븐에 굽는다"] * 3}])
def test_ai_suggestion_must_be_simple(full, monkeypatch, bad):
    answers = [dish(**bad), dish()]
    monkeypatch.setattr(main, "write_suggestion", lambda *args: answers.pop(0))
    r = full.post("/api/suggest", json={"message": "아무거나", "simple": True})
    assert r.json()["recipe"]["minutes"] == 10 and not answers
    answers += [dish(**bad)]
    assert full.post("/api/suggest", json={"message": "아무거나"}).status_code == 200 and not answers  # 버튼이 없으면 그대로


# ── 사용자 화면 ──
pytest.importorskip("streamlit.testing.v1")
from test_user_app import api as screen_api, click, login


def test_button_sends_simple(screen_api):
    from streamlit.testing.v1 import AppTest
    from test_user_app import USER
    page = AppTest.from_file(os.path.join(USER, "user_app.py"), default_timeout=20).run()
    login(page)
    page.text_area[0].set_value("김치 있어")
    click(page, "자취 요리만 추천받기")
    click(page, "AI에게 물어보기")
    assert [(p, b["simple"], b["exclude"]) for p, b in screen_api.asked] == [("recommend", True, ["새우"]), ("suggest", True, ["새우"])]
    click(page, "추천받기")
    assert screen_api.asked[-1][1]["simple"] is False


@pytest.mark.parametrize("message,word", [
    ("콩 알레르기 있어", "콩"), ("콩이랑 우유 못 먹어", "콩"), ("콩 들어간 거 빼고 국물", "콩"), ("대두 알레르기가 있어요", "콩"),
    ("밀 알레르기 있어, 면 요리", "밀"), ("밀은 못 먹어", "밀"), ("글루텐 빼고", "밀"), ("김치 있고 밀 알러지 있어", "밀")])
def test_allergy_sentence(full, message, word):
    found = ask(full, message)
    assert found and not [r["name"] for r in found if CONTAINS[word] & set(r["ingredients"] + r["seasonings"])]


@pytest.mark.parametrize("message", ["맛있게 먹고 싶어", "요리하기 싫어, 간단한 거", "김밥 말고 다른 거", "콩나물 있어", "밀키트 말고"])
def test_ordinary_sentence_excludes_nothing(full, message):
    r = full.post("/api/recommend", json={"message": message}).json()
    assert r["exclude"] == [] and r["recipes"]


def test_photos():
    """사진 목록의 요리가 실제로 있고, 사진 파일과 출처가 두 앱에 똑같이 들어 있는지 확인"""
    root = pathlib.Path(__file__).parent.parent
    user, admin = ((root / app / "photos.py").read_text() for app in ("user", "admin"))
    assert user == admin
    space = {}
    exec(user, space)
    names = {r["name"] for r in RECIPES}
    assert "돼지고기김치볶음" in space["PHOTOS"]
    for name, (file, author, url) in space["PHOTOS"].items():
        assert name in names and author and url.startswith("https://www.flickr.com/photos/")
        assert all((root / app / "static/photos" / file).stat().st_size > 0 for app in ("user", "admin"))


def test_wheat_words_agree(full):
    """밀가루, 밀, 글루텐은 어떤 말로 적어도 똑같은 요리를 거름"""
    texts = ["밀가루 빼고 추천해줘", "밀 빼고 추천해줘", "글루텐 빼고 추천해줘", "밀 알레르기 있어", "밀가루 알레르기 있어", "글루텐 알레르기 있어"]
    results = [names(ask(full, text)) for text in texts]
    assert all(found == results[0] for found in results) and "소고기카레" not in results[0]
