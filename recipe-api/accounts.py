# 회원 계정과 로그인 (Python 기본 도구와 ChromaDB만 씀)
# 비밀번호와 로그인 토큰은 원문을 저장하지 않고, 되돌릴 수 없는 해시만 저장함
import hashlib, hmac, json, secrets, threading, time
from datetime import datetime, timedelta, timezone

MAX_USERS = 1000  # 회원 수 제한. 장난 가입으로 DB가 가득 차지 않게 함
MAX_FAILS = 5  # 비밀번호를 이만큼 틀리면 잠금
LOCK_SECONDS = 5 * 60
SESSION_SECONDS = 12 * 60 * 60
KST = timezone(timedelta(hours=9))


class AccountError(Exception):
    """화면에 알릴 오류. status는 HTTP 상태 코드"""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=5)
    return f"{salt}${key.hex()}"


def same_password(password, saved):
    return hmac.compare_digest(hash_password(password, saved.split("$")[0]), saved)


def token_id(token):
    return hashlib.sha256(token.encode()).hexdigest()


NO_USER = hash_password(secrets.token_hex(16))  # 없는 아이디도 같은 시간이 걸리게 해, 응답 시간으로 가입 여부를 알 수 없게 함


def cannot_eat(user):
    """못 먹는 재료. 이 칸이 생기기 전에 가입한 회원은 빈 목록.
    건강과 관련된 정보라 본인과 백업에만 주고, 관리자 회원 목록과 로그에는 넣지 않음"""
    return json.loads(user.get("cannot_eat", "[]"))


class Accounts:
    """users, sessions는 컬렉션을 돌려주는 함수.
    회원의 stamp는 비밀번호 변경이나 정지 때 바뀌는 값. 로그인 때의 stamp와 다르면 그 로그인은 무효"""
    def __init__(self, users, sessions):
        self.users, self.sessions = users, sessions
        self.lock = threading.Lock()  # 비밀번호 계산은 메모리와 CPU를 많이 쓰므로 한 번에 하나씩 함

    def find(self, username):
        found = self.users().get(ids=[username], include=["metadatas"])["metadatas"]
        return found[0] if found else None

    def need(self, username):
        user = self.find(username)
        if not user:
            raise AccountError(404, "없는 회원입니다.")
        return user

    def register(self, username, password):
        box = self.users()
        if self.find(username):
            raise AccountError(409, "이미 쓰고 있는 아이디입니다.")
        if box.count() >= MAX_USERS:
            raise AccountError(429, "지금은 더 가입할 수 없습니다.")
        with self.lock:
            hashed = hash_password(password)
        stamp = secrets.token_hex(8)
        # 이미 있는 ID면 add는 덮어쓰지 않음. 동시에 가입하면 먼저 저장된 쪽만 성공함
        box.add(ids=[username], embeddings=[[1.0]], metadatas=[{
            "username": username, "password": hashed, "stamp": stamp, "disabled": False,
            "fails": 0, "locked_until": 0.0, "created_at": f"{datetime.now(KST):%Y-%m-%d %H:%M}"}])
        if self.need(username)["stamp"] != stamp:
            raise AccountError(409, "이미 쓰고 있는 아이디입니다.")

    def check_password(self, username, password):
        with self.lock:
            user = self.find(username)
            if user and user["locked_until"] > time.time():
                raise AccountError(429, "비밀번호를 여러 번 틀려 잠겼습니다. 5분 뒤에 다시 시도하세요.")
            if user:
                # 계산하기 전에 실패로 적어 두고 맞으면 지움. 한꺼번에 여러 번 시도해 제한을 피하지 못하게 함
                fails = user["fails"] + 1
                locked = fails >= MAX_FAILS
                self.change(username, fails=0 if locked else fails,
                            locked_until=time.time() + LOCK_SECONDS if locked else 0.0)
            if not same_password(password, user["password"] if user else NO_USER) or not user:
                raise AccountError(401, "아이디나 비밀번호가 맞지 않습니다.")
            self.change(username, fails=0, locked_until=0.0)
        if user["disabled"]:
            raise AccountError(403, "이용이 정지된 계정입니다. 관리자에게 문의하세요.")
        return user

    def change(self, username, **values):
        # 적은 칸만 바뀌고 나머지 칸은 그대로 남음
        self.users().update(ids=[username], metadatas=[values])

    def open_session(self, user):
        box, now = self.sessions(), time.time()
        box.delete(where={"expires": {"$lt": now}})  # 만료된 로그인 치우기
        token = secrets.token_urlsafe(32)
        box.add(ids=[token_id(token)], embeddings=[[1.0]], metadatas=[{
            "username": user["username"], "stamp": user["stamp"], "expires": now + SESSION_SECONDS}])
        return token

    def login(self, username, password):
        return self.open_session(self.check_password(username, password))

    def current(self, token):
        """토큰의 주인을 찾음. 만료, 정지, 삭제, 비밀번호 변경이면 401"""
        found = self.sessions().get(ids=[token_id(token)], include=["metadatas"])["metadatas"] if token else []
        user = self.find(found[0]["username"]) if found else None
        if (not user or user["disabled"] or found[0]["expires"] < time.time()
                or found[0]["stamp"] != user["stamp"]):
            raise AccountError(401, "로그인이 필요합니다.")
        return user

    def logout(self, token):
        if token:
            self.sessions().delete(ids=[token_id(token)])

    def close_sessions(self, username):
        self.sessions().delete(where={"username": username})

    def set_password(self, username, password):
        with self.lock:
            hashed = hash_password(password)
        self.change(username, password=hashed, stamp=secrets.token_hex(8), fails=0, locked_until=0.0)
        self.close_sessions(username)

    def change_password(self, token, old, new):
        """본인이 비밀번호를 바꿈. 다른 곳의 로그인은 모두 풀리고 새 토큰을 받음"""
        username = self.current(token)["username"]
        self.check_password(username, old)
        self.set_password(username, new)
        return self.open_session(self.need(username))

    def set_cannot_eat(self, token, items):
        items = list(dict.fromkeys(items))
        self.change(self.current(token)["username"], cannot_eat=json.dumps(items, ensure_ascii=False))
        return items

    # ── 관리자용 ──
    def list(self):
        users = self.users().get(include=["metadatas"])["metadatas"]
        return [{"username": u["username"], "created_at": u["created_at"], "disabled": u["disabled"],
                 "locked": u["locked_until"] > time.time()} for u in sorted(users, key=lambda u: u["username"])]

    def export(self):
        """백업용. 비밀번호는 해시 그대로이고, 로그인 세션과 stamp는 넣지 않음"""
        users = self.users().get(include=["metadatas"])["metadatas"]
        return [{**{k: u[k] for k in ("username", "password", "created_at", "disabled")}, "cannot_eat": cannot_eat(u)}
                for u in sorted(users, key=lambda u: u["username"])]

    def restore(self, users):
        """백업한 때의 상태로 되돌림. stamp를 새로 만들어 예전 로그인은 모두 무효가 됨. 백업에 없는 회원은 그대로 둠.
        못 먹는 재료가 없던 때의 백업이면, 지금 저장된 재료를 지우지 않고 그대로 둠"""
        data = list({u["username"]: u for u in users}.values())
        names = [u["username"] for u in data]
        now = {u["username"]: cannot_eat(u) for u in self.users().get(ids=names, include=["metadatas"])["metadatas"]}
        foods = [now.get(u["username"], []) if u.get("cannot_eat") is None else u["cannot_eat"] for u in data]
        self.users().upsert(ids=names, embeddings=[[1.0]] * len(data), metadatas=[
            {**u, "cannot_eat": json.dumps(food, ensure_ascii=False), "stamp": secrets.token_hex(8), "fails": 0, "locked_until": 0.0} for u, food in zip(data, foods)])
        self.sessions().delete(where={"username": {"$in": names}})
        return len(data)

    def set_disabled(self, username, disabled):
        self.need(username)
        self.change(username, disabled=disabled, stamp=secrets.token_hex(8))
        self.close_sessions(username)

    def reset_password(self, username):
        self.need(username)
        password = secrets.token_urlsafe(9)
        self.set_password(username, password)
        return password

    def delete(self, username):
        self.need(username)
        self.users().delete(ids=[username])
        self.close_sessions(username)
