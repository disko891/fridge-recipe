# 재료 찾기 규칙 시험: python -m pytest tests -q
import os, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "recipe-api"))
from ingredients import parse, parse_unknown, expand_exclude, contains, violations

KNOWN = {"계란", "김치", "김", "무", "떡", "밥", "대파", "두부", "감자", "새우", "오징어", "새우젓", "돼지고기",
         "소고기", "닭고기", "양파", "오이", "우유", "참치캔", "소면", "당근", "마요네즈", "버섯"}
CASES = [
    ("계란이랑 김치 있어, 매콤한 거", ["계란", "김치"], [], False),
    ("달걀하고 파만 남았어", ["계란", "대파"], [], False),
    ("새우랑 오징어 빼고 추천해줘", [], ["새우", "오징어"], False),
    ("계란 있는데 새우 알레르기 있어", ["계란"], ["새우"], False),
    ("고기 없이 두부로 만드는 거", ["두부"], ["고기"], False),
    ("감자랑 양파 있고 오이는 싫어", ["감자", "양파"], ["오이"], False),
    ("해산물 못 먹어, 감자 있어", ["감자"], ["해산물"], False),
    ("너무 배고파 아무거나", [], [], False),
    ("김밥 말고 다른 거", [], [], False),
    ("안 매운 떡볶이", ["떡"], [], True),
    ("매운 거 못 먹어요 닭고기 있어요", ["닭고기"], [], True),
    ("김이랑 밥 있어", ["김", "밥"], [], False),
    ("돼지고기 말고 소고기로", ["소고기"], ["돼지고기"], False),
    ("비빔밥 먹고 싶어", [], [], False),
    ("우유 안 먹어요. 버섯 있음", ["버섯"], ["우유"], False),
    ("두부하고 대파밖에 없어", ["두부", "대파"], [], False),
    ("매콤한 두부 요리", ["두부"], [], False),
]


@pytest.mark.parametrize("message,have,exclude,mild", CASES)
def test_parse(message, have, exclude, mild):
    assert parse(message, KNOWN)[:3] == (have, exclude, mild)


def test_search_text():
    assert "계란" not in parse("계란 빼고 간단한 한그릇", KNOWN)[3]


def test_expand():
    assert {"새우", "새우젓", "오징어", "참치캔"} <= expand_exclude(["해산물"])
    assert "햄" in expand_exclude(["돼지고기"])
    assert "계란" in expand_exclude(["달걀"])


# ── AI 제안에 쓰는 규칙 ──
@pytest.mark.parametrize("message,found", [
    ("땅콩 알레르기 있어, 닭가슴살로", {"땅콩"}),
    ("땅콩이나 호두 빼고", {"땅콩", "호두"}),
    ("땅콩, 호두, 잣 알레르기", {"땅콩", "호두", "잣"}),
    ("김치 있고 잣은 못 먹어", {"잣"}),
    ("계란 있어, 키위 못 먹어", {"키위"}),
    ("시간 없어 빨리 되는 거", set()),
    ("두부하고 대파밖에 없어", set()),
    ("매운 거 못 먹어요 닭고기 있어요", set()),
])
def test_unknown(message, found):
    assert set(parse_unknown(message, KNOWN)) == found


def test_contains():
    assert contains("파를 넣는다", "파") and not contains("파프리카를 볶는다", "파")
    assert contains("다진 돼지 고기", "돼지고기")


def recipe(*ingredients, name="요리", steps=()):
    return {"name": name, "ingredients": list(ingredients), "seasonings": [], "steps": list(steps)}


@pytest.mark.parametrize("r,exclude,mild,ok", [
    (recipe("건새우"), ["새우"], False, False),
    (recipe("바지락"), ["해산물"], False, False),
    (recipe("두부", steps=["달걀을 푼다"]), ["계란"], False, False),
    (recipe("모차렐라 치즈"), ["우유"], False, False),
    (recipe("떡", steps=["고추장을 넣는다"]), [], True, False),
    (recipe("감자", "양파"), ["새우", "땅콩"], True, True),
])
def test_violations(r, exclude, mild, ok):
    assert (violations(r, exclude, mild) == []) == ok
