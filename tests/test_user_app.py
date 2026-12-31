# 사용자 화면 시험: python3 -m pytest tests -q (streamlit, requests가 필요함. API는 가짜를 씀)
import os, sys
import pytest
pytest.importorskip("streamlit.testing.v1")
requests = pytest.importorskip("requests")
import streamlit as st
from streamlit.testing.v1 import AppTest

USER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "user")
sys.path.insert(0, USER)
RECIPE = {"name": "김치볶음밥", "desc": "볶음밥", "reason": "좋아요", "ingredients": ["김치"], "seasonings": [], "minutes": 10,
          "steps": ["볶는다"], "have": ["김치"], "missing": [], "source": "시험"}


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


class FakeApi:
    def __init__(self):
        self.foods, self.asked = ["새우"], []
        self.foods_status = self.me_status = 200  # None이면 연결 실패
        self.ai_down = set()  # 503을 돌려줄 주소: recommend, suggest

    def request(self, method, url, json=None, **kwargs):
        path = url.split("/api/")[1]
        if path == "ingredients":
            return Reply({"ingredients": ["계란", "김치"], "groups": ["고기"]})
        if path in ("recommend", "suggest"):
            self.asked.append((path, json))
            if path in self.ai_down:
                return Reply({"detail": "쓸 수 있는 AI 서버가 없습니다."}, 503)
            base = {"have": [], "exclude": json["exclude"], "not_spicy": False}
            return Reply({**base, "recipe": RECIPE} if path == "suggest" else {**base, "recipes": [RECIPE]})
        if path == "auth/login":
            return Reply({"username": json["username"], "token": "t"})
        if path == "auth/me":
            return Reply({"detail": "로그인이 필요합니다."}, self.me_status)
        if path == "auth/cannot-eat":
            if self.foods_status is None:
                raise requests.ConnectionError()
            if method == "PUT":
                self.foods = json["items"]
            return Reply({"items": self.foods}, self.foods_status)
        return Reply({})


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(requests, "request", fake.request)
    monkeypatch.setattr(requests, "get", lambda url, **k: fake.request("GET", url, **k))
    monkeypatch.setattr(requests, "post", lambda url, **k: fake.request("POST", url, **k))
    st.cache_data.clear()
    return fake


@pytest.fixture
def at(api):
    return AppTest.from_file(os.path.join(USER, "user_app.py"), default_timeout=20).run()


def click(at, label):
    [b for b in at.button if b.label == label][-1].click().run()
    assert not at.exception


def login(at):
    click(at, "로그인")
    at.text_input[0].set_value("minsu")
    at.text_input[1].set_value("password-1")
    click(at, "로그인")
    assert "token" in at.session_state


def ask(at, exclude=()):
    at.text_area[0].set_value("김치 있어")
    [m for m in at.multiselect if m.label.startswith("뺄 재료")][0].set_value(list(exclude))
    click(at, "추천받기")


def texts(at, kind="caption"):
    return " ".join(x.value for x in getattr(at, kind))


def test_guest_is_same_as_before(api, at):
    api.foods_status = None  # 회원 API가 멈춰도 상관없음
    ask(at, ["계란"])
    click(at, "AI에게 물어보기")
    assert [(p, b["exclude"]) for p, b in api.asked] == [("recommend", ["계란"]), ("suggest", ["계란"])]
    assert "뺀 재료: 계란" in texts(at) and "자동으로 뺀 재료" not in texts(at)
    assert "못 먹는 재료" not in [b.label for b in at.button]


def test_saved_foods_are_merged(api, at):
    login(at)
    ask(at, ["계란"])
    click(at, "AI에게 물어보기")
    assert [(p, b["exclude"]) for p, b in api.asked] == [("recommend", ["계란", "새우"]), ("suggest", ["계란", "새우"])]
    assert texts(at).count("자동으로 뺀 재료: 새우") == 2
    assert "제품 성분표를 직접 확인하세요" in texts(at)


@pytest.mark.parametrize("status", [None, 500, 404])
def test_stop_when_foods_cannot_be_loaded(api, at, status):
    login(at)
    api.foods_status = status
    ask(at)
    assert not api.asked and "불러오지 못해 멈췄습니다" in texts(at, "error")
    assert "result" not in at.session_state


def test_ai_stops_when_foods_cannot_be_loaded(api, at):
    login(at)
    ask(at)
    api.foods_status = None
    click(at, "AI에게 물어보기")
    assert [p for p, _ in api.asked] == ["recommend"] and "불러오지 못해 멈췄습니다" in texts(at, "error")


@pytest.mark.parametrize("where", ["me_status", "foods_status"])
def test_lost_login_does_not_become_guest(api, at, where):
    login(at)
    setattr(api, where, 401)
    ask(at)
    assert not api.asked and "token" not in at.session_state
    assert "다시 로그인한 뒤 추천받으세요" in texts(at, "error") + texts(at, "warning")


def test_save_clears_results_and_keeps_old_items(api, at):
    login(at)
    ask(at)
    click(at, "못 먹는 재료")
    box = [m for m in at.multiselect if m.label.startswith("못 먹는 재료")][0]
    assert box.options == ["고기", "계란", "김치", "새우"] and box.value == ["새우"]  # 새우는 목록에서 빠졌지만 저장돼 있음
    box.set_value(["새우", "고기"])
    click(at, "저장")
    assert api.foods == ["새우", "고기"] and "result" not in at.session_state and "저장했습니다" in texts(at, "success")


def test_foods_changed_elsewhere(api, at):
    login(at)
    ask(at)
    api.foods = ["김치"]
    click(at, "AI에게 물어보기")
    assert len(api.asked) == 1 and "result" not in at.session_state and "다시 받아" in texts(at, "warning")


def test_logout_clears_results(api, at):
    login(at)
    ask(at)
    click(at, "로그아웃")
    assert not any(k in at.session_state for k in ("token", "result", "auto", "ai", "question"))


AI_DOWN = "지금 AI가 응답하지 않아 추천할 수 없습니다. 잠시 후 다시 시도하세요."


def test_recommend_tells_ai_is_down(api, at):
    api.ai_down = {"recommend"}
    ask(at)
    assert texts(at, "error") == AI_DOWN and "result" not in at.session_state


def test_suggest_tells_ai_is_down(api, at):
    ask(at)
    api.ai_down = {"suggest"}
    click(at, "AI에게 물어보기")
    assert texts(at, "error") == AI_DOWN and "result" in at.session_state  # 위의 추천은 그대로 남음


@pytest.mark.parametrize("servers", [{"main": False, "backup": True}, {"main": False, "backup": False}])
def test_admin_shows_ai_status(monkeypatch, servers):
    down = not any(servers.values())

    def request(method, url, **kwargs):
        reply = Reply({"all_down": down, "servers": servers} if url.endswith("/api/ai-status") else {"status": "ok"})
        reply.text = ""
        return reply
    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setattr(requests, "get", lambda url, **k: request("GET", url))
    at = AppTest.from_file(os.path.join(USER, "..", "admin", "admin_app.py"), default_timeout=20)
    at.session_state["login"] = True
    at.run()
    at.sidebar.radio[0].set_value("서비스 상태").run()
    assert not at.exception
    assert "기본 AI (main) → 응답 없음" in texts(at, "markdown")
    assert ("예비 AI (backup) → " + ("응답 없음" if down else "응답함")) in texts(at, "markdown")
    assert ("모두 멈췄습니다" in texts(at, "error")) == down
