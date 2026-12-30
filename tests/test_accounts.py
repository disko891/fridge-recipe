# 회원가입, 로그인, 회원 관리 시험: python3 -m pytest tests -q
# chromadb, fastapi, httpx, ollama가 필요함. 실제 DB 대신 메모리에만 있는 ChromaDB를 씀
import os, sys, uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
chromadb = pytest.importorskip("chromadb")
pytest.importorskip("ollama")
pytest.importorskip("httpx")
testclient = pytest.importorskip("fastapi.testclient")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "recipe-api"))
import accounts as rules
import main

ADMIN = {"X-Admin-Token": "admin-token"}
GOOD = {"username": "minsu_1", "password": "password-1"}


@pytest.fixture
def api(monkeypatch):
    db = chromadb.EphemeralClient()
    monkeypatch.setattr(main, "get_client", lambda: db)
    monkeypatch.setattr(main, "COLLECTION_NAME", f"t{uuid.uuid4().hex[:8]}")
    monkeypatch.setattr(main, "ADMIN_API_TOKEN", "admin-token")
    return testclient.TestClient(main.app)


def signup(api, **kwargs):
    return api.post("/api/auth/signup", json={**GOOD, **kwargs})


def login(api, **kwargs):
    return api.post("/api/auth/login", json={**GOOD, **kwargs})


def token(api, **kwargs):
    return {"X-User-Token": login(api, **kwargs).json()["token"]}


def me(api, headers):
    return api.get("/api/auth/me", headers=headers).status_code


def test_signup_login_logout(api):
    assert signup(api).status_code == 200
    user = token(api)
    assert api.get("/api/auth/me", headers=user).json()["username"] == "minsu_1"
    api.post("/api/auth/logout", headers=user)
    assert me(api, user) == 401 and me(api, {}) == 401


@pytest.mark.parametrize("wrong", [{"username": "abc"}, {"username": "Minsu"}, {"username": "민수민수"}, {"password": "short"}])
def test_bad_signup(api, wrong):
    assert signup(api, **wrong).status_code == 422


def test_duplicate_keeps_first(api):
    signup(api)
    assert signup(api, password="password-2").status_code == 409
    assert login(api).status_code == 200


def test_signup_at_same_time(api):
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda i: signup(api, password=f"password-{i}").status_code, range(4)))
    assert sorted(codes) == [200, 409, 409, 409]
    assert login(api, password=f"password-{codes.index(200)}").status_code == 200


def test_user_limit(api, monkeypatch):
    monkeypatch.setattr(rules, "MAX_USERS", 1)
    signup(api)
    assert signup(api, username="other").status_code == 429


def test_wrong_password_and_unknown_user_look_same(api):
    signup(api)
    a, b = login(api, password="wrong"), login(api, username="nobody")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_lock(api, monkeypatch):
    signup(api)
    for _ in range(rules.MAX_FAILS):
        assert login(api, password="wrong").status_code == 401
    assert login(api).status_code == 429
    now = rules.time.time()
    monkeypatch.setattr(rules.time, "time", lambda: now + rules.LOCK_SECONDS + 1)
    assert login(api).status_code == 200


def test_success_clears_fails(api):
    signup(api)
    for _ in range(2):
        for _ in range(rules.MAX_FAILS - 1):
            login(api, password="wrong")
        assert login(api).status_code == 200


def test_session_expires(api, monkeypatch):
    signup(api)
    user = token(api)
    now = rules.time.time()
    monkeypatch.setattr(rules.time, "time", lambda: now + rules.SESSION_SECONDS + 1)
    assert me(api, user) == 401


def test_change_password(api):
    signup(api)
    here, there = token(api), token(api)
    body = {"old": "password-1", "new": "password-2"}
    assert api.post("/api/auth/password", json={**body, "old": "wrong"}, headers=here).status_code == 401
    new = api.post("/api/auth/password", json=body, headers=here).json()["token"]
    assert me(api, {"X-User-Token": new}) == 200 and me(api, there) == 401
    assert login(api).status_code == 401 and login(api, password="password-2").status_code == 200


def test_nothing_secret_is_stored_or_listed(api):
    signup(api)
    user = token(api)
    users = main.accounts.users().get()
    assert "password-1" not in str(users)
    assert user["X-User-Token"] not in str(main.accounts.sessions().get())
    listed = api.get("/api/users", headers=ADMIN).json()
    assert listed["count"] == 1
    assert set(listed["users"][0]) == {"username", "created_at", "disabled", "locked"}


def test_admin_suspend(api):
    signup(api)
    user = token(api)
    assert api.post("/api/users/minsu_1/status", json={"disabled": True}, headers=ADMIN).status_code == 200
    assert me(api, user) == 401 and login(api).status_code == 403
    api.post("/api/users/minsu_1/status", json={"disabled": False}, headers=ADMIN)
    assert me(api, user) == 401 and login(api).status_code == 200


def test_admin_reset_password(api):
    signup(api)
    user = token(api)
    new = api.post("/api/users/minsu_1/reset-password", headers=ADMIN).json()["password"]
    assert me(api, user) == 401 and login(api).status_code == 401
    assert login(api, password=new).status_code == 200


def test_admin_delete(api):
    signup(api)
    user = token(api)
    assert api.delete("/api/users/minsu_1", headers=ADMIN).status_code == 200
    signup(api)  # 같은 아이디로 다시 가입해도 옛 로그인은 살아나지 않음
    assert me(api, user) == 401
    assert api.delete("/api/users/nobody", headers=ADMIN).status_code == 404


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/api/users", None), ("POST", "/api/users/minsu_1/status", {"disabled": True}),
    ("GET", "/api/users/export", None), ("POST", "/api/users/restore", []),
    ("POST", "/api/users/minsu_1/reset-password", None), ("DELETE", "/api/users/minsu_1", None)])
def test_admin_token_required(api, method, path, body):
    signup(api)
    user = token(api)
    assert api.request(method, path, json=body, headers=user).status_code == 401
    assert login(api).status_code == 200


def export(api):
    return api.get("/api/users/export", headers=ADMIN).json()["users"]


def restore(api, users):
    return api.post("/api/users/restore", json=users, headers=ADMIN)


def test_export_and_restore(api):
    signup(api)
    user = token(api)
    saved = export(api)
    assert set(saved[0]) == {"username", "password", "created_at", "disabled", "cannot_eat"}  # 세션은 없음
    assert "password-1" not in str(saved)
    signup(api, username="later")
    api.delete("/api/users/minsu_1", headers=ADMIN)
    assert restore(api, saved).json() == {"saved": 1}
    assert login(api).status_code == 200 and me(api, user) == 401
    assert login(api, username="later").status_code == 200  # 백업에 없는 회원은 그대로


def test_restore_closes_logins_and_lock(api):
    signup(api)
    user, saved = token(api), export(api)
    for _ in range(rules.MAX_FAILS):
        login(api, password="wrong")
    restore(api, saved)
    assert me(api, user) == 401 and main.accounts.sessions().count() == 0
    assert login(api).status_code == 200


def test_restore_keeps_suspension(api):
    signup(api)
    api.post("/api/users/minsu_1/status", json={"disabled": True}, headers=ADMIN)
    saved = export(api)
    api.delete("/api/users/minsu_1", headers=ADMIN)
    restore(api, saved)
    assert login(api).status_code == 403


def test_restore_full_backup(api):
    signup(api)
    one = export(api)[0]
    many = [{**one, "username": f"user_{i}"} for i in range(rules.MAX_USERS)]
    assert restore(api, many).json()["saved"] == rules.MAX_USERS
    assert len(export(api)) == rules.MAX_USERS + 1


def test_bad_restore_hides_values(api, caplog):
    signup(api)
    good = export(api)[0]
    for bad in ([], {"a": good["password"]}, [good, {**good, "password": "plain-secret"}], [{**good, "username": "X"}]):
        r = restore(api, bad)
        assert r.status_code == 422
        assert good["password"] not in r.text + caplog.text and "plain-secret" not in r.text + caplog.text
    assert login(api).status_code == 200  # 하나라도 틀리면 아무것도 바꾸지 않음


# ── 못 먹는 재료 ──
def foods(api, headers):
    return api.get("/api/auth/cannot-eat", headers=headers)


def save_foods(api, headers, items):
    return api.put("/api/auth/cannot-eat", json={"items": items}, headers=headers)


def test_cannot_eat_is_only_mine(api):
    signup(api)
    signup(api, username="other")
    mine, other = token(api), token(api, username="other")
    assert foods(api, mine).json() == {"items": []}  # 이 정보가 없는 회원
    assert save_foods(api, mine, ["새우", " 우유 ", "새우"]).json() == {"items": ["새우", "우유"]}
    assert foods(api, mine).json()["items"] == ["새우", "우유"] and foods(api, other).json()["items"] == []
    assert login(api).status_code == 200  # 다른 회원 정보는 그대로
    assert save_foods(api, mine, []).json() == {"items": []}


def test_cannot_eat_needs_login(api):
    signup(api)
    user = token(api)
    api.post("/api/auth/logout", headers=user)
    for headers in ({}, user, ADMIN):
        assert foods(api, headers).status_code == save_foods(api, headers, ["새우"]).status_code == 401


def test_cannot_eat_limits(api):
    signup(api)
    user = token(api)
    assert save_foods(api, user, [f"{i:030}" for i in range(20)]).status_code == 200
    for bad in ([str(i) for i in range(21)], ["가" * 31], [""], ["  "]):
        assert save_foods(api, user, bad).status_code == 422
    assert len(foods(api, user).json()["items"]) == 20


def test_cannot_eat_in_backup_but_not_in_list_or_log(api, caplog):
    caplog.set_level("INFO")
    signup(api)
    save_foods(api, token(api), ["새우"])
    assert "새우" not in api.get("/api/users", headers=ADMIN).text
    saved = export(api)
    assert saved[0]["cannot_eat"] == ["새우"]
    api.delete("/api/users/minsu_1", headers=ADMIN)
    restore(api, saved)
    assert foods(api, token(api)).json()["items"] == ["새우"]
    assert "새우" not in caplog.text


def test_restore_backup_without_cannot_eat(api):
    signup(api)
    save_foods(api, token(api), ["새우"])
    old = [{k: v for k, v in export(api)[0].items() if k != "cannot_eat"}]
    assert restore(api, old).status_code == 200
    assert foods(api, token(api)).json()["items"] == ["새우"]  # 지금 있는 회원의 것은 지우지 않음
    api.delete("/api/users/minsu_1", headers=ADMIN)
    restore(api, old)
    assert foods(api, token(api)).json()["items"] == []


def test_suggest_log_hides_ingredients(api, monkeypatch, caplog):
    dish = {"name": "새우볶음", "desc": "볶음", "ingredients": ["새우"], "seasonings": [], "minutes": 10, "steps": ["볶는다"] * 3}
    answers = iter([dish, ValueError("새우")])

    def fake(*args):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(main, "write_suggestion", fake)
    assert api.post("/api/suggest", json={"message": "볶음", "exclude": ["새우"]}).status_code == 502
    assert "버림" in caplog.text and "실패" in caplog.text and "새우" not in caplog.text
