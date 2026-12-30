# 레시피와 회원 백업, 되살리기 (Python 기본 도구만 씀)
# 백업:     python backup.py
# 되살리기: python backup.py restore            (가장 최근 백업)
#           python backup.py restore 파일이름   (고른 백업)
# 회원 되살리기는 따로 지정할 때만 함: python backup.py restore-users [파일이름]
# 회원 파일에는 비밀번호 해시가 있으므로 내용을 화면이나 로그에 내보내지 않음
import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = os.environ.get("API_URL", "http://localhost:8000")
TOKEN = os.environ.get("ADMIN_API_TOKEN", "")
FOLDER = Path(os.environ.get("BACKUP_DIR", "/tmp/backup"))
KEEP = int(os.environ.get("BACKUP_KEEP", "14"))  # 남겨 둘 백업 개수
KST = timezone(timedelta(hours=9))


def call(body=None, tries=10, wait=15, path="/api/recipes"):
    """API를 부름. PC를 막 켰을 때는 API가 늦게 준비되므로 기다리며 다시 시도함"""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{API_URL}{path}", data,
                                 {"X-Admin-Token": TOKEN, "Content-Type": "application/json"})
    for i in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500:  # 토큰이 틀린 것처럼 기다려도 낫지 않는 오류
                # 회원 API의 오류 내용에는 보낸 값이 섞일 수 있어 코드만 남김
                sys.exit(f"실패: API 오류 {e.code}" + (f" {e.read().decode()}" if path == "/api/recipes" else ""))
            error = e
        except OSError as e:
            error = e
        print(f"API 응답 없음 ({i}/{tries}): {error}", flush=True)
        if i < tries:
            time.sleep(wait)
    sys.exit("실패: API에 연결할 수 없습니다.")


def files(kind="recipes"):
    return sorted(FOLDER.glob(f"{kind}-*.json"))


def save(kind, items):
    """소유자만 읽을 수 있는 파일로 저장하고, 같은 종류의 오래된 백업을 지움"""
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"{kind}-{datetime.now(KST):%Y%m%d-%H%M%S}.json"
    temp = path.with_suffix(".tmp")  # 다 쓴 뒤에 이름을 바꿔, 쓰다 만 파일이 백업으로 남지 않게 함
    with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)  # 쓰다 만 파일이 이미 있었어도 권한을 맞춤
        f.write(json.dumps(items, ensure_ascii=False, indent=1))
    temp.replace(path)
    for old in files(kind)[:-KEEP]:
        old.unlink()
    return path


def backup():
    recipes = call()["recipes"]
    if not recipes:
        # 빈 백업이 쌓여 정상 백업을 밀어내지 않게 함
        print("레시피가 0개라 백업하지 않았습니다. 이전 백업은 그대로 둡니다.")
        return
    path = save("recipes", recipes)
    print(f"백업 완료: {path.name}, 레시피 {len(recipes)}개, 보관 중인 백업 {len(files())}개")


def backup_users():
    users = call(path="/api/users/export")["users"]
    if not users:
        print("회원이 0명이라 백업하지 않았습니다. 이전 백업은 그대로 둡니다.")
        return
    path = save("users", users)
    print(f"회원 백업 완료: {path.name}, 회원 {len(users)}명, 보관 중인 백업 {len(files('users'))}개")


def choose(kind, name):
    if not files(kind):
        sys.exit("실패: 백업 파일이 없습니다.")
    path = FOLDER / Path(name).name if name else files(kind)[-1]
    if not path.is_file():
        sys.exit(f"실패: {path.name} 파일이 없습니다. 있는 백업: {', '.join(p.name for p in files(kind))}")
    return path


def restore(name=None):
    if name and Path(name).name.startswith("users-"):
        sys.exit("실패: 회원 백업 파일입니다. 회원은 restore-users로 되살리세요.")
    path = choose("recipes", name)
    saved = call(json.loads(path.read_text(encoding="utf-8")))["saved"]
    print(f"되살리기 완료: {path.name}, 레시피 {saved}개")


def restore_users(name=None):
    if name and not Path(name).name.startswith("users-"):
        sys.exit("실패: 회원 백업 파일(users-날짜-시각.json)이 아닙니다.")
    path = choose("users", name)
    saved = call(json.loads(path.read_text(encoding="utf-8")), path="/api/users/restore")["saved"]
    print(f"회원 되살리기 완료: {path.name}, 회원 {saved}명. 예전 로그인은 모두 풀렸습니다.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["restore"]:
        restore(*sys.argv[2:3])
    elif sys.argv[1:2] == ["restore-users"]:
        restore_users(*sys.argv[2:3])
    elif len(sys.argv) == 1:
        backup()  # 레시피를 먼저 끝냄. 회원 백업이 실패해도 레시피 백업은 남음
        backup_users()
    else:
        sys.exit("사용법: python backup.py [restore [파일이름] | restore-users [파일이름]]")
