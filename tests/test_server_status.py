# 관리자 화면의 서버 상태 시험: python3 -m pytest tests/test_server_status.py -q (GPU 숫자는 가짜를 씀)
import os, sys
import pytest
pytest.importorskip("streamlit.testing.v1")
requests = pytest.importorskip("requests")
from streamlit.testing.v1 import AppTest

ADMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "admin")
sys.path.insert(0, ADMIN)
import server_status as s

GOOD = """# TYPE pc_gpu_up gauge
pc_gpu_up 1
pc_gpu_utilization_ratio 0.37
pc_gpu_memory_used_bytes 5368709120
pc_gpu_memory_total_bytes 8589934592
pc_gpu_temperature_celsius 61
pc_gpu_power_watts 88.5
pc_gpu_thermal_slowdown 0
pc_ollama_up 1
pc_ollama_model_size_bytes{model="gemma3:4b"} 4294967296
pc_ollama_model_gpu_bytes{model="gemma3:4b"} 4294967296
pc_ollama_model_installed{model="gemma3:4b"} 1
pc_ollama_model_installed{model="embeddinggemma"} 1
pc_windows_disk_total_bytes 1000000000000
pc_windows_disk_free_bytes 50000000000
"""


class Reply:
    def __init__(self, text="", body=None, status=200):
        self.text, self.body, self.status_code = text, body, status

    def json(self):
        return self.body


def page(monkeypatch, metrics):
    """metrics가 None이면 exporter에 연결되지 않는 PC"""
    def get(url, **kwargs):
        if not url.endswith("/metrics"):
            return Reply("ok")
        if metrics is None:
            raise requests.ConnectionError()
        return metrics if isinstance(metrics, Reply) else Reply(metrics)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "request",
                        lambda *a, **k: Reply(body={"all_down": False, "servers": {"main": True}}))
    at = AppTest.from_file(os.path.join(ADMIN, "admin_app.py"), default_timeout=20)
    at.session_state["login"] = True
    at.run()
    at.sidebar.radio[0].set_value("서비스 상태").run()
    assert not at.exception
    html = " ".join(e.proto.body for e in at.get("html"))
    # 어떤 경우에도 CPU, 메모리와 원래 있던 상태는 그대로 나와야 함
    assert "<h4>CPU</h4><b>" in html and "<h4>메모리</h4><b>" in html
    assert any("기본 AI (main) → 응답함" in e.value for e in at.markdown)
    return at, html


def test_all_values(monkeypatch):
    at, html = page(monkeypatch, GOOD)
    for text in ["<b>37%</b>", "5.0GB / 8.0GB", "<b>61°C</b>", "<b>88W</b>", "열로 느려지지 않음",
                 "GPU에서 실행 중", "쉬는 중", "거의 가득 참"]:  # 디스크 95%
        assert text in html, text
    assert not at.warning and not at.error


@pytest.mark.parametrize("metrics", [None, "", "<html>다른 프로그램</html>", Reply(status=500)])
def test_exporter_missing(monkeypatch, metrics):
    at, html = page(monkeypatch, metrics)
    assert "응답하지 않습니다" in at.warning[0].value and "GPU 사용률" not in html


def test_gpu_down(monkeypatch):
    at, _ = page(monkeypatch, "pc_gpu_up 0\npc_ollama_up 0\n")
    assert "드라이버" in at.warning[0].value and "Ollama" in at.error[0].value


def test_missing_value_is_not_zero(monkeypatch):
    """GPU 사용률을 알려 주지 않는 PC에서 0%라고 하지 않음"""
    _, html = page(monkeypatch, GOOD.replace("pc_gpu_utilization_ratio 0.37\n", ""))
    assert '<h4>GPU 사용률</h4><b class="none">값 없음</b>' in html


def test_model_states():
    m = s.parse('pc_ollama_model_size_bytes{model="a"} 100\npc_ollama_model_gpu_bytes{model="a"} 60\n'
                'pc_ollama_model_installed{model="b"} 0\npc_ollama_model_size_bytes{model="<script>"} 1\n')
    rows = s.model_rows(m)
    assert "GPU 60%, 나머지는 CPU" in rows and "설치 안 됨" in rows and "<script>" not in rows


def test_cpu_and_memory(tmp_path):
    assert s.cpu_percent((100, 200), (175, 300)) == 25
    assert s.cpu_percent((100, 200), (100, 200)) is None and s.cpu_percent(None, (1, 2)) is None
    f = tmp_path / "meminfo"
    f.write_text("MemTotal: 1000 kB\nMemFree: 10 kB\nMemAvailable: 400 kB\nHugePages_Total: 0\n")
    assert s.read_memory(f) == (600 * 1024, 1000 * 1024)
    assert s.read_memory(tmp_path / "none") == (None, None) and s.cpu_ticks(tmp_path / "none") is None


def test_reads_real_exporter_output(monkeypatch):
    """진짜 exporter가 만든 글을 그대로 읽을 수 있는지 봄"""
    sys.path.insert(0, os.path.join(ADMIN, "..", "monitoring"))
    import gpu_ollama_exporter as e
    monkeypatch.setattr(e, "ask_smi", lambda fields: {"utilization.gpu": "37", "memory.used": "1024", "memory.total": "8151",
                                                      "temperature.gpu": "50", "power.draw": "[N/A]"})
    models = [{"name": "gemma3:4b", "size": 4, "size_vram": 2}]
    monkeypatch.setattr(e, "ask_ollama", lambda path: models)
    m = s.parse(e.collect())
    assert m["pc_gpu_utilization_ratio"][""] == 0.37 and "pc_gpu_power_watts" not in m
    assert m["pc_ollama_model_gpu_bytes"]["gemma3:4b"] == 2 and m["pc_ollama_model_installed"]["embeddinggemma"] == 0
