# 상태 확인 시험: AI가 멈추거나 느려도 readyz와 로그인은 되고, Chroma가 멈추면 readyz가 503이어야 함
import asyncio, threading
import pytest
pytest.importorskip("chromadb")
httpx = pytest.importorskip("httpx")
from test_accounts import api, login, main, signup  # api는 메모리 ChromaDB를 쓰는 fixture


class FakeAI:
    def __init__(self, ok):
        self.ok, self.calls = ok, 0

    def answer(self, **kwargs):
        self.calls += 1
        if not self.ok:
            raise ConnectionError("꺼짐")
        return {}

    list = chat = embed = answer


@pytest.fixture
def set_ai(monkeypatch):
    def use(main_ok, backup_ok):
        servers = [("main", FakeAI(main_ok)), ("backup", FakeAI(backup_ok))]
        monkeypatch.setattr(main, "health_ai", servers)
        monkeypatch.setattr(main, "ai", main.Failover(servers))
        return [client for _, client in servers]
    return use


def test_ai_down_keeps_ready_and_login(api, set_ai):
    servers = set_ai(False, False)
    r = api.get("/api/readyz")
    assert r.status_code == 200 and r.json() == {"status": "ready"}
    assert signup(api).status_code == 200 and login(api).status_code == 200
    assert [s.calls for s in servers] == [0, 0]  # AI에는 아예 연결하지 않음


def test_ai_down_gives_503(api, set_ai):
    set_ai(False, False)
    recipe = {"id": "r1", "name": "계란국", "ingredients": ["계란"], "seasonings": [], "tags": [], "desc": "국", "steps": ["끓인다"]}
    main.get_collection().add(ids=["r1"], embeddings=[[1.0]], metadatas=[{"recipe": main.json.dumps(recipe)}])
    for path in ("recommend", "suggest"):
        assert api.post(f"/api/{path}", json={"message": "계란 있어"}).status_code == 503


def test_chroma_down_is_not_ready(api, set_ai, monkeypatch):
    set_ai(True, True)

    def broken():
        raise ConnectionError("Chroma 꺼짐")
    monkeypatch.setattr(main, "get_client", broken)
    assert api.get("/api/readyz").status_code == 503
    assert api.get("/api/healthz").status_code == 200


@pytest.mark.parametrize("main_ok,backup_ok", [(True, True), (False, True), (False, False)])
def test_ai_status(api, set_ai, main_ok, backup_ok):
    set_ai(main_ok, backup_ok)
    r = api.get("/api/ai-status")
    assert r.status_code == 200
    assert r.json() == {"all_down": not (main_ok or backup_ok), "servers": {"main": main_ok, "backup": backup_ok}}


def test_slow_ai_does_not_block_readyz(api, monkeypatch):
    """느린 AI를 기다리는 요청이 공용 스레드(40개)를 다 써도 readyz와 healthz는 바로 답함"""
    release, lock, waiting = threading.Event(), threading.Lock(), []

    def slow(servers):
        with lock:
            waiting.append(1)
        release.wait(30)
        return {"main": True}
    monkeypatch.setattr(main, "check_servers", slow)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as client:
            busy = [asyncio.create_task(client.get("/api/ai-status")) for _ in range(60)]
            try:
                for _ in range(500):
                    if len(waiting) >= 40:
                        break
                    await asyncio.sleep(0.01)
                assert len(waiting) == 40  # 공용 스레드가 꽉 참
                for path in ("readyz", "healthz"):
                    r = await asyncio.wait_for(client.get(f"/api/{path}"), 3)
                    assert r.status_code == 200
            finally:
                release.set()
                await asyncio.gather(*busy)
    asyncio.run(run())
