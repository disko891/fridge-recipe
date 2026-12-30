# AI 예비 연결, 백업, 제안 확인 규칙 시험: python3 -m pytest tests -q
import importlib, json, os, runpy, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "recipe-api"))
from failover import AIDown, Failover, first_alive
from ingredients import check_proposal, hidden


class FakeAI:
    def __init__(self, name, ok=True):
        self.name, self.ok, self.calls = name, ok, 0

    def chat(self, **kwargs):
        self.calls += 1
        if not self.ok:
            raise ConnectionError("꺼짐")
        return self.name

    list = chat


def pair(main_ok, backup_ok, rest=30):
    main, backup = FakeAI("PC1", main_ok), FakeAI("PC2", backup_ok)
    return main, backup, Failover([("main", main), ("backup", backup)], rest)


# ── AI 예비 연결 ──
def test_main_first():
    main, backup, ai = pair(True, True)
    assert ai.run("chat") == "PC1" and backup.calls == 0


def test_switch_and_skip_dead_server():
    main, backup, ai = pair(False, True)
    assert ai.run("chat") == "PC2" and ai.run("chat") == "PC2"
    assert main.calls == 1  # 방금 실패한 서버는 잠시 건너뜀


def test_return_to_main():
    main, backup, ai = pair(False, True, rest=0)
    ai.run("chat")
    main.ok = True
    assert ai.run("chat") == "PC1"


def test_all_down():
    _, _, ai = pair(False, False)
    with pytest.raises(AIDown):
        ai.run("chat")


def test_no_backup_configured():
    main = FakeAI("PC1")
    assert Failover([("main", main)]).run("chat") == "PC1"


def test_first_alive():
    assert first_alive([("main", FakeAI("", False)), ("backup", FakeAI(""))]) == "backup"
    with pytest.raises(AIDown):
        first_alive([("main", FakeAI("", False))])


# ── 백업과 되살리기 ──
users = {}  # 가짜 회원 DB. "broken"이 들어 있으면 회원 API가 실패함


def run(monkeypatch, *args):
    """python backup.py를 직접 실행한 것과 같음"""
    monkeypatch.setattr(sys, "argv", ["backup.py", *args])
    runpy.run_module("backup", run_name="__main__")


@pytest.fixture
def store(tmp_path, monkeypatch):
    """가짜 레시피 API와 회원 API"""
    db = {"r001": {"id": "r001", "name": "김치볶음밥"}}
    users.clear()
    users["minsu"] = {"username": "minsu", "password": "비밀해시"}

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/users/export":
                self.answer({"users": list(users.values())}, 401 if "broken" in users else 200)
            else:
                self.answer({"recipes": list(db.values())})

        def do_POST(self):
            items = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/users/restore":
                if "broken" in users:
                    return self.answer({"detail": items}, 422)
                users.update({i["username"]: i for i in items})
            else:
                db.update({i["id"]: i for i in items})
            self.answer({"saved": len(items)})

        def answer(self, body, status=200):
            ok = self.headers["X-Admin-Token"] == "t"
            self.send_response(status if ok else 401)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for key, value in {"API_URL": f"http://127.0.0.1:{server.server_port}", "ADMIN_API_TOKEN": "t",
                       "BACKUP_DIR": str(tmp_path), "BACKUP_KEEP": "2", "no_proxy": "127.0.0.1"}.items():
        monkeypatch.setenv(key, value)
    import backup
    yield db, importlib.reload(backup), tmp_path
    server.shutdown()


def test_backup_and_restore(store):
    db, backup, _ = store
    backup.backup()
    db.clear()
    backup.restore()
    assert db["r001"]["name"] == "김치볶음밥"


def test_empty_db_keeps_old_backup(store):
    db, backup, folder = store
    backup.backup()
    db.clear()
    backup.backup()
    assert len(list(folder.iterdir())) == 1


def test_keep_only_recent(store):
    _, backup, folder = store
    for day in ("20260101", "20260102", "20260103"):
        (folder / f"recipes-{day}-120000.json").write_text("[]")
    backup.backup()
    names = sorted(p.name for p in folder.iterdir())
    assert len(names) == 2 and names[0] == "recipes-20260103-120000.json"


def test_wrong_token(store):
    _, backup, folder = store
    backup.TOKEN = "틀림".encode().hex()
    with pytest.raises(SystemExit):
        backup.backup()
    assert not list(folder.iterdir())


def test_run_saves_both_owner_only(store, monkeypatch, capsys):
    _, _, folder = store
    run(monkeypatch)
    saved = sorted(folder.iterdir())
    assert [p.name.split("-")[0] for p in saved] == ["recipes", "users"]
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in saved)
    assert "비밀해시" not in "".join(capsys.readouterr())


def test_no_users_is_skipped(store, monkeypatch):
    _, _, folder = store
    users.clear()
    run(monkeypatch)
    assert [p.name.split("-")[0] for p in folder.iterdir()] == ["recipes"]


def test_users_failure_keeps_recipe_backup(store, monkeypatch, capsys):
    _, _, folder = store
    users["broken"] = {}
    with pytest.raises(SystemExit) as error:
        run(monkeypatch)
    assert error.value.code  # Job이 실패로 표시됨
    assert [p.name.split("-")[0] for p in folder.iterdir()] == ["recipes"]


def test_kinds_are_kept_separately(store, monkeypatch):
    _, _, folder = store
    for day in ("20260101", "20260102", "20260103"):
        for kind in ("recipes", "users"):
            (folder / f"{kind}-{day}-120000.json").write_text("[]")
    run(monkeypatch)
    for kind in ("recipes", "users"):
        names = sorted(p.name for p in folder.glob(f"{kind}-*"))
        assert len(names) == 2 and names[0] == f"{kind}-20260103-120000.json"


def test_restore_only_what_is_asked(store, monkeypatch):
    db, _, _ = store
    run(monkeypatch)
    db.clear()
    users.clear()
    run(monkeypatch, "restore")
    assert db and not users
    db.clear()
    run(monkeypatch, "restore-users")
    assert users["minsu"]["password"] == "비밀해시" and not db


def test_wrong_kind_of_file_is_refused(store, monkeypatch):
    db, _, folder = store
    run(monkeypatch)
    names = {p.name.split("-")[0]: p.name for p in folder.iterdir()}
    for args in (("restore", names["users"]), ("restore-users", names["recipes"])):
        with pytest.raises(SystemExit, match="실패"):
            run(monkeypatch, *args)


def test_restore_error_hides_hash(store, monkeypatch, capsys):
    run(monkeypatch)
    users["broken"] = {}
    with pytest.raises(SystemExit) as error:
        run(monkeypatch, "restore-users")
    assert "422" in str(error.value.code)
    assert "비밀해시" not in str(error.value.code) + "".join(capsys.readouterr())


# ── 사용자 제안 ──
RECIPES = [{"name": "계란국", "ingredients": ["계란", "대파", "새우"], "seasonings": ["소금"]}]


def proposal(**kwargs):
    return {"name": "두부국", "ingredients": ["계란"], "seasonings": ["소금"], "steps": ["계란을 푼다"], **kwargs}


@pytest.mark.parametrize("p,word", [
    (proposal(name="계란 국"), "같은 이름"),
    (proposal(steps=["새우를 넣는다"]), "재료 칸에 없습니다: 새우"),
    (proposal(ingredients=["계란", "전복"]), "전복"),
    (proposal(seasonings=["소금", "청양고추"]), "매운"),
])
def test_check_proposal(p, word):
    assert any(word in c for c in check_proposal(p, RECIPES))


def test_clean_proposal():
    assert check_proposal(proposal(steps=["달걀을 푼다"]), RECIPES) == []


def test_new_ingredient_is_filtered():
    r = {"name": "전복죽", "ingredients": ["전복", "밥"], "seasonings": ["참기름"]}
    assert hidden(r, ["해산물"], False) and not hidden(r, ["고기"], False)
    assert not hidden({**r, "ingredients": ["멸치육수"]}, ["고기"], False)
