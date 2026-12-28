# 레시피 백업과 되살리기 (Python 기본 도구만 씀)
# 백업:     python backup.py
# 되살리기: python backup.py restore            (가장 최근 백업)
#           python backup.py restore 파일이름   (고른 백업)
import json, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = os.environ.get("API_URL", "http://localhost:8000")
TOKEN = os.environ.get("ADMIN_API_TOKEN", "")
FOLDER = Path(os.environ.get("BACKUP_DIR", "/tmp/backup"))
KEEP = int(os.environ.get("BACKUP_KEEP", "14"))  # 남겨 둘 백업 개수
KST = timezone(timedelta(hours=9))


def call(body=None, tries=10, wait=15):
    """레시피 API를 부름. PC를 막 켰을 때는 API가 늦게 준비되므로 기다리며 다시 시도함"""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{API_URL}/api/recipes", data,
                                 {"X-Admin-Token": TOKEN, "Content-Type": "application/json"})
    for i in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500:  # 토큰이 틀린 것처럼 기다려도 낫지 않는 오류
                sys.exit(f"실패: API 오류 {e.code} {e.read().decode()}")
            error = e
        except OSError as e:
            error = e
        print(f"API 응답 없음 ({i}/{tries}): {error}", flush=True)
        if i < tries:
            time.sleep(wait)
    sys.exit("실패: API에 연결할 수 없습니다.")


def files():
    return sorted(FOLDER.glob("recipes-*.json"))


def backup():
    recipes = call()["recipes"]
    if not recipes:
        # 빈 백업이 쌓여 정상 백업을 밀어내지 않게 함
        print("레시피가 0개라 백업하지 않았습니다. 이전 백업은 그대로 둡니다.")
        return
    FOLDER.mkdir(parents=True, exist_ok=True)
    path = FOLDER / f"recipes-{datetime.now(KST):%Y%m%d-%H%M%S}.json"
    temp = path.with_suffix(".tmp")  # 다 쓴 뒤에 이름을 바꿔, 쓰다 만 파일이 백업으로 남지 않게 함
    temp.write_text(json.dumps(recipes, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)
    for old in files()[:-KEEP]:
        old.unlink()
    print(f"백업 완료: {path.name}, 레시피 {len(recipes)}개, 보관 중인 백업 {len(files())}개")


def restore(name=None):
    if not files():
        sys.exit("실패: 백업 파일이 없습니다.")
    path = FOLDER / Path(name).name if name else files()[-1]
    if not path.is_file():
        sys.exit(f"실패: {path.name} 파일이 없습니다. 있는 백업: {', '.join(p.name for p in files())}")
    saved = call(json.loads(path.read_text(encoding="utf-8")))["saved"]
    print(f"되살리기 완료: {path.name}, 레시피 {saved}개")


if __name__ == "__main__":
    if sys.argv[1:2] == ["restore"]:
        restore(*sys.argv[2:3])
    elif len(sys.argv) == 1:
        backup()
    else:
        sys.exit("사용법: python backup.py [restore [파일이름]]")
