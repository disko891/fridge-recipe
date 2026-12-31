# AI 예비 연결: 앞의 Ollama가 실패하면 다음 Ollama에 같은 일을 시킴
import logging, time

log = logging.getLogger("recipe-api")


class Failover:
    """servers는 (이름, 연결) 목록. 앞에 있는 것이 먼저 쓰는 서버"""

    def __init__(self, servers, rest=30):
        self.servers = servers
        self.rest = rest  # 실패한 서버를 이 시간(초) 동안 뒤로 미룸. 멈춘 서버를 요청마다 기다리지 않게 함
        self.failed_at = {}

    def order(self):
        now = time.monotonic()
        return sorted(self.servers, key=lambda s: now - self.failed_at.get(s[0], -self.rest) < self.rest)

    def run(self, method, **kwargs):
        """차례로 시도해 처음 성공한 답을 돌려줌. 모두 실패하면 마지막 오류를 냄"""
        error = None
        for name, client in self.order():
            try:
                result = getattr(client, method)(**kwargs)
            except Exception as e:
                self.failed_at[name] = time.monotonic()
                log.warning("AI 서버 %s의 %s 실패: %s", name, method, e)
                error = e
                continue
            if name != self.servers[0][0]:
                log.info("AI 예비 연결 사용: %s가 %s에 답함", name, method)
            return result
        raise AIDown("쓸 수 있는 AI 서버가 없습니다.") from error


class AIDown(Exception):
    """모든 AI 서버가 실패함"""


def check_servers(servers):
    """상태 확인용: 서버마다 지금 응답하는지 알려 줌. 예: {"main": False, "backup": True}"""
    result = {}
    for name, client in servers:
        try:
            client.list()
            result[name] = True
        except Exception as e:
            log.warning("AI 서버 %s 상태 확인 실패: %s", name, e)
            result[name] = False
    return result
