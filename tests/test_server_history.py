# 관리자 화면의 시간별 그래프 시험: python3 -m pytest tests/test_server_history.py -q (Prometheus의 답은 가짜를 씀)
import os, sys, time
import pytest
pytest.importorskip("streamlit.testing.v1")
requests = pytest.importorskip("requests")
from streamlit.testing.v1 import AppTest

ADMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "admin")
sys.path.insert(0, ADMIN)
import server_history as h


class Reply:
    def __init__(self, body=None, status=200):
        self.text, self.body, self.status_code = "", body, status

    def json(self):
        if self.body is None:
            raise ValueError
        return self.body


def series(*values):
    return Reply({"data": {"result": [{"values": list(values)}] if values else []}})


def page(monkeypatch, answer, url="http://prom:9090"):
    """answer: Prometheus에 물을 때마다 부르는 함수"""
    asked = []

    def get(url, params=None, **kwargs):
        if "query_range" not in url:
            return Reply(status=500)
        asked.append(params)
        return answer(params)
    monkeypatch.setattr(h, "PROMETHEUS_URL", url)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "request",
                        lambda *a, **k: Reply({"all_down": False, "servers": {"main": True}}))
    at = AppTest.from_file(os.path.join(ADMIN, "admin_app.py"), default_timeout=20)
    at.session_state["login"] = True
    at.run()
    at.sidebar.radio[0].set_value("서비스 상태").run()
    assert not at.exception
    # 그래프가 없어도 원래 있던 상태는 그대로 나와야 함
    assert any("기본 AI (main) → 응답함" in e.value for e in at.markdown)
    return at, asked


def charts(at):
    return len(at.get("vega_lite_chart"))


def test_all_charts(monkeypatch):
    at, asked = page(monkeypatch, lambda p: series([p["end"] - p["step"], "10"], [p["end"], "20"]))
    assert charts(at) == len(h.CHARTS) == len(asked)
    assert not any(w in a["query"] for a in asked for w in ("WINDOW", "RATE"))
    assert asked[0]["end"] - asked[0]["start"] == 3600


def test_change_range(monkeypatch):
    at, asked = page(monkeypatch, lambda p: series([p["end"], "10"]))
    at.session_state["history_range"] = "7일"
    at.run()
    assert not at.exception and asked[-1]["end"] - asked[-1]["start"] == 7 * 86400


def test_no_prometheus_on_this_pc(monkeypatch):
    at, asked = page(monkeypatch, None, url="")
    assert "연결되지 않은 PC" in at.info[0].value and not asked and not charts(at)


def refuse(params):
    raise requests.ConnectionError()


@pytest.mark.parametrize("answer", [refuse, lambda p: Reply(status=503), lambda p: Reply(), lambda p: Reply({"data": None})])
def test_prometheus_down_asks_once(monkeypatch, answer):
    at, asked = page(monkeypatch, answer)
    assert any("Prometheus가 응답하지 않습니다" in w.value for w in at.warning) and len(asked) == 1 and not charts(at)


def test_no_records(monkeypatch):
    at, _ = page(monkeypatch, lambda p: series())
    assert "쌓인 기록이 없습니다" in at.info[0].value and not charts(at)


def test_one_value_missing(monkeypatch):
    """GPU 사용률을 알려 주지 않는 PC에서도 나머지 그래프는 나옴"""
    at, _ = page(monkeypatch, lambda p: series() if "utilization" in p["query"] else series([p["end"], "10"]))
    assert charts(at) == len(h.CHARTS) - 1 and any("기록 없음" in c.value for c in at.caption)


def test_gap_is_not_zero():
    rows = h.fill({0: 1.0, 60: 2.0, 240: 3.0}, 0, 300, 60)
    assert rows["값"].isna().tolist() == [False, False, True, True, False, True]
    assert rows["혼자"].tolist() == [False, False, False, False, True, False]


def test_nan_is_dropped(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: series([60, "NaN"], [120, "+Inf"], [180, "5"]))
    assert h.ask("q", 0, 300, 60) == {180: 5.0}
