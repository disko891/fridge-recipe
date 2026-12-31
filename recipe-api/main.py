import asyncio, os, re, hmac, json, time, logging, secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Annotated, Any
import chromadb
import numpy as np
import httpx
import ollama
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from ingredients import GROUPS, ALIASES, WIDE, parse, parse_unknown, expand_exclude, contains, violations, hidden, check_proposal
from failover import AIDown, Failover, check_servers
from accounts import MAX_USERS, AccountError, Accounts, cannot_eat

# 로그 형식: 시간, 수준, 내용 (kubectl logs로 확인)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("recipe-api")
logging.getLogger("httpx").setLevel(logging.WARNING)

# 설정값은 모두 환경 변수로 받음 (쿠버네티스에서는 ConfigMap, Secret이 넣어 줌)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_URL_BACKUP = os.environ.get("OLLAMA_URL_BACKUP", "")  # 예비 AI 서버(PC2). 비워 두면 쓰지 않음
CHROMA_HOST = os.environ.get("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.environ.get("CHROMA_PORT", "8000"))
COLLECTION_NAME = os.environ.get("COLLECTION_NAME", "recipes")
LLM_MODEL = os.environ.get("LLM_MODEL", "gemma3:4b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "embeddinggemma")
N_RESULTS = int(os.environ.get("N_RESULTS", "3"))
INGREDIENT_WEIGHT = float(os.environ.get("INGREDIENT_WEIGHT", "0.3"))
ADMIN_API_TOKEN = os.environ.get("ADMIN_API_TOKEN", "")
NO_SOURCE = "출처 미기록"  # 출처 칸이 없던 때에 저장한 레시피에 붙임
SIMPLE_TAG = "자취생"  # 자취 요리(20분 이하, 주재료 4개 이하, 오븐 없이)의 특징에 적는 말
SIMPLE_MINUTES, SIMPLE_INGREDIENTS = 20, 4
MAX_PROPOSALS = 100  # 승인 대기 제안의 최대 개수. 장난으로 DB가 가득 차지 않게 함

# AI 서버 목록: 앞의 것을 먼저 쓰고, 실패하면 다음 것을 씀
AI_URLS = [("main", OLLAMA_URL)] + ([("backup", OLLAMA_URL_BACKUP)] if OLLAMA_URL_BACKUP else [])
ai = Failover([(name, ollama.Client(host=url, timeout=httpx.Timeout(60, connect=3))) for name, url in AI_URLS])
health_ai = [(name, ollama.Client(host=url, timeout=2)) for name, url in AI_URLS]  # 상태 확인용: 2초 안에 응답 없으면 실패
# readyz 전용 스레드. AI를 기다리는 요청이 공용 스레드를 다 써도 readyz는 밀리지 않음
ready_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="readyz")
app = FastAPI(title="Fridge Recipe API", version="1.6.0")


@app.exception_handler(AIDown)
def ai_down(request, error):
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(AccountError)
def account_error(request, error):
    return JSONResponse(status_code=error.status, content={"detail": str(error)})


@lru_cache(maxsize=1)
def get_client():
    # 접속은 한 번만 만들어 계속 씀 (요청마다 새로 만들면 메모리가 계속 늘어남)
    return chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)


def get_collection():
    return get_client().get_or_create_collection(name=COLLECTION_NAME, metadata={"hnsw:space": "cosine"})


def get_proposals():
    # 승인 전 제안은 레시피와 다른 컬렉션에 둠. 그래서 추천에 절대 섞이지 않음
    return get_client().get_or_create_collection(name=f"{COLLECTION_NAME}-proposals")


# 회원과 로그인도 레시피와 다른 컬렉션에 둠
accounts = Accounts(lambda: get_client().get_or_create_collection(name=f"{COLLECTION_NAME}-users"),
                    lambda: get_client().get_or_create_collection(name=f"{COLLECTION_NAME}-sessions"))


def check_admin(token):
    if not ADMIN_API_TOKEN or not hmac.compare_digest(token.encode(), ADMIN_API_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="관리자 토큰이 올바르지 않습니다.")


class Recipe(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_-]{1,40}$")
    name: str = Field(min_length=1)
    ingredients: list[str] = Field(min_length=1)
    seasonings: list[str] = []
    tags: list[str] = []
    minutes: int | None = Field(default=None, gt=0)  # 걸리는 시간. 자료에 없으면 비워 둠(null)
    desc: str = Field(min_length=1)
    steps: list[str] = Field(min_length=1)
    source: str = Field(default=NO_SOURCE, min_length=1, max_length=200)  # 어디서 가져온 레시피인지


Word = Annotated[str, Field(min_length=1, max_length=30)]
Step = Annotated[str, Field(min_length=1, max_length=200)]


class Proposal(BaseModel):
    """사용자가 보내는 레시피 제안. 누구나 보낼 수 있으므로 길이와 개수를 제한함"""
    model_config = {"str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=40)
    ingredients: list[Word] = Field(min_length=1, max_length=20)
    seasonings: list[Word] = Field(default=[], max_length=20)
    minutes: int | None = Field(default=None, gt=0, le=600)
    desc: str = Field(min_length=1, max_length=200)
    steps: list[Step] = Field(min_length=1, max_length=15)
    reference: str = Field(default="", max_length=150)  # 참고한 책이나 웹 주소. 직접 만든 요리면 비움


NewPassword = Annotated[str, Field(min_length=8, max_length=64)]


class SignupRequest(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_]{4,20}$")
    password: NewPassword


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=64)


class PasswordRequest(BaseModel):
    old: str = Field(min_length=1, max_length=64)
    new: NewPassword


class StatusRequest(BaseModel):
    disabled: bool


Foods = Annotated[list[Word], Field(max_length=20)]


class CannotEatRequest(BaseModel):
    """회원이 저장하는 못 먹는 재료"""
    model_config = {"str_strip_whitespace": True}
    items: Foods


class UserBackup(BaseModel):
    """백업 파일 속 회원 한 명. password는 비밀번호가 아니라 해시"""
    username: str = Field(pattern=r"^[a-z0-9_]{4,20}$")
    password: str = Field(pattern=r"^[0-9a-f]{32}\$[0-9a-f]{128}$")
    created_at: str = Field(max_length=20)
    disabled: bool
    cannot_eat: Foods | None = None  # 이 칸이 없던 때의 백업이면 None


user_backups = TypeAdapter(Annotated[list[UserBackup], Field(min_length=1, max_length=MAX_USERS)])


class RecommendRequest(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    have: list[str] = []
    exclude: list[str] = []
    simple: bool = False  # True면 자취 요리만


class SuggestRequest(RecommendRequest):
    avoid: list[str] = Field(default=[], max_length=20)  # 이미 화면에 나온 요리 이름. 다른 요리를 제안하게 함


class Suggestion(BaseModel):
    """AI가 지켜야 하는 답의 형식. 어긋나면 버림"""
    name: str = Field(min_length=1, max_length=40)
    desc: str = Field(min_length=1, max_length=200)
    ingredients: list[str] = Field(min_length=1, max_length=10)
    seasonings: list[str] = Field(max_length=10)
    minutes: int = Field(ge=5, le=180)
    steps: list[str] = Field(min_length=3, max_length=7)


# embeddinggemma 모델 카드가 정한 문서용·질문용 머리말
def doc_text(r):
    return (f"title: none | text: {r['name']}. {r['desc']}. "
            f"재료: {', '.join(r['ingredients'])}. 특징: {', '.join(r['tags'])}")


def query_text(q):
    return f"task: search result | query: {q}"


def read_recipe(meta):
    return {"source": NO_SOURCE, "minutes": None, **json.loads(meta["recipe"])}


def load_all(collection):
    return [read_recipe(m) for m in collection.get(include=["metadatas"])["metadatas"]]


def distances(vectors, question):
    """저장된 레시피 벡터마다 질문 벡터와의 코사인 거리. 0에 가까울수록 뜻이 가까움"""
    vectors, question = np.asarray(vectors, dtype=float), np.asarray(question, dtype=float)
    size = np.linalg.norm(vectors, axis=1) * np.linalg.norm(question)
    return (1 - vectors @ question / np.maximum(size, 1e-12)).tolist()


def default_reason(r):
    if r["have"]:
        return (f"가지고 있는 재료({', '.join(r['have'])})를 쓸 수 있"
                + (f"고 {r['minutes']}분이면 만듭니다." if r["minutes"] else "습니다."))
    return f"{r['desc']}입니다."


def write_reasons(message, recipes):
    """추천 이유를 LLM이 씀. 실패하면 규칙으로 만든 문장을 그대로 씀"""
    lines = [f"{i}. {r['name']}: {r['desc']}. 특징: {', '.join(r['tags'])}." + (f" {r['minutes']}분" if r["minutes"] else "")
             for i, r in enumerate(recipes, 1)]
    prompt = f"""사용자의 요청에 맞춰 고른 요리입니다. 요리마다 추천 이유를 한국어 존댓말 한 문장으로 쓰세요.
아래 요리 정보에 있는 내용만 사용하고, 없는 재료나 효능은 쓰지 마세요.

[사용자 요청]
{message}

[요리 정보]
{chr(10).join(lines)}"""
    n = len(recipes)
    schema = {"type": "object", "required": ["reasons"], "properties": {
        "reasons": {"type": "array", "items": {"type": "string"}, "minItems": n, "maxItems": n}}}
    resp = ai.run("chat", model=LLM_MODEL, messages=[{"role": "user", "content": prompt}], format=schema,
                  options={"temperature": 0, "num_ctx": 2048, "num_predict": 400}, keep_alive="30m")
    reasons = json.loads(resp["message"]["content"])["reasons"]
    if len(reasons) != n or not all(x.strip() for x in reasons):
        raise ValueError("추천 이유 개수가 맞지 않음")
    # "김치볶음밥: ..."처럼 이름을 앞에 붙이면 화면 제목과 겹치므로 지움
    return [x.strip().removeprefix(f"{r['name']}:").strip() for x, r in zip(reasons, recipes)]


def write_suggestion(message, have, exclude, not_spicy, avoid, seasoning_names, warning="", simple=False):
    """LLM이 자기 지식으로 요리 하나를 씀. 저장된 레시피를 보지 않음"""
    rules = [f"- 있는 재료: {', '.join(have) or '적지 않음'}. 있는 재료를 되도록 쓰세요."]
    if exclude:
        rules.append(f"- 절대 쓰면 안 되는 재료: {', '.join(exclude)}. 이 재료가 들어간 양념이나 가공식품도 쓰지 마세요.")
    if not_spicy:
        rules.append("- 맵지 않게: 고추, 고춧가루, 고추장을 쓰지 마세요.")
    if simple:
        rules.append(f"- 자취생이 해 먹는 간단한 요리: 주재료 {SIMPLE_INGREDIENTS}개 이하, {SIMPLE_MINUTES}분 이하, "
                     "프라이팬이나 냄비만 쓰고 오븐은 쓰지 마세요.")
    if avoid:
        rules.append(f"- 이미 추천한 요리이니 피하세요: {', '.join(avoid)}")
    if warning:
        rules.append(f"- {warning}")
    prompt = f"""집에서 만들 수 있는, 실제로 있는 요리 하나를 한국어로 제안하세요.

[사용자 요청]
{message}

[지킬 것]
{chr(10).join(rules)}
- ingredients에는 주재료 이름만, seasonings에는 양념 이름만 쓰세요. 양은 쓰지 마세요.
- steps에 나오는 재료는 모두 ingredients나 seasonings에 있어야 합니다.
- steps는 만드는 순서대로 3~6개, 불 세기와 익히는 시간을 넣어 한 문장씩 쓰세요. 번호는 쓰지 마세요.
- steps에는 실제로 하는 일만 쓰고, 맛 칭찬이나 "취향에 따라" 같은 말은 쓰지 마세요.
- minutes는 재료 손질부터 완성까지 걸리는 시간입니다.
- 고기, 계란, 해산물은 속까지 완전히 익히세요.
- desc는 요리를 소개하는 존댓말 한 문장입니다."""
    texts = {"type": "array", "items": {"type": "string"}}
    schema = {"type": "object",
              "required": ["name", "desc", "ingredients", "seasonings", "minutes", "steps"],
              "properties": {"name": {"type": "string"}, "desc": {"type": "string"},
                             "ingredients": {**texts, "minItems": 1, "maxItems": 8},
                             "seasonings": {**texts, "maxItems": 8}, "minutes": {"type": "integer"},
                             "steps": {**texts, "minItems": 3, "maxItems": 6}}}
    resp = ai.run("chat", model=LLM_MODEL, messages=[{"role": "user", "content": prompt}], format=schema,
                  options={"temperature": 0.3, "num_ctx": 2048, "num_predict": 700}, keep_alive="30m")
    s = Suggestion.model_validate_json(resp["message"]["content"]).model_dump()
    for key in ("ingredients", "seasonings", "steps"):
        s[key] = [x for x in dict.fromkeys(x.strip() for x in s[key]) if x]
    # AI가 간장, 설탕 같은 양념을 재료 칸에 적으면 양념 칸으로 옮기고, 물은 뺌
    moved = [x for x in s["ingredients"] if x.replace(" ", "") in seasoning_names]
    s["ingredients"] = [x for x in s["ingredients"] if x not in moved and x != "물"]
    s["seasonings"] = [x for x in dict.fromkeys(s["seasonings"] + moved) if x != "물"]
    s["steps"] = [re.sub(r"^\d+[.)]\s*", "", x) for x in s["steps"]]
    if not s["ingredients"] or len(s["steps"]) < 3:
        raise ValueError("재료나 만드는 법이 비어 있음")
    # 만드는 법에 적은 시간의 합보다 전체 시간이 짧으면 맞춤 ("5~10분"은 10분으로 셈)
    s["minutes"] = max(s["minutes"], sum(int(x) for x in re.findall(r"(\d+)\s*분", " ".join(s["steps"]))))
    return s


# ── 상태 확인 ─────────────────────────────────────
@app.get("/api/healthz")
async def healthz():  # async라서 공용 스레드를 기다리지 않음
    return {"status": "ok"}


@app.get("/api/readyz")
async def readyz():
    """Chroma만 확인함. AI가 멈춰도 로그인, 제안, 백업은 되어야 하므로 AI 상태는 /api/ai-status로 따로 알림"""
    try:
        await asyncio.get_running_loop().run_in_executor(ready_pool, get_collection)
    except Exception as e:
        log.warning("readyz 실패: %s", e)
        return JSONResponse(status_code=503, content={"status": "not ready", "reason": str(e)})
    return {"status": "ready"}


@app.get("/api/ai-status")
def ai_status():
    """AI 서버마다 응답하는지 알려 줌. main은 PC1의 AI, backup은 예비인 PC2의 AI"""
    servers = check_servers(health_ai)
    return {"all_down": not any(servers.values()), "servers": servers}


# ── 사용자 기능 ───────────────────────────────────
@app.get("/api/ingredients")
def ingredients():
    recipes = load_all(get_collection())
    return {"ingredients": sorted({x for r in recipes for x in r["ingredients"]}),
            "groups": sorted([*GROUPS, "콩"])}  # 콩은 두부, 간장, 고추장까지 함께 뺌


@app.post("/api/recommend")
def recommend(req: RecommendRequest):
    start = time.time()
    collection = get_collection()
    stored = collection.get(include=["metadatas", "embeddings"])
    if not stored["ids"]:
        raise HTTPException(status_code=409, detail="등록된 레시피가 없습니다.")

    # 1) 문장에서 재료 조건 찾기 (규칙)
    recipes = [read_recipe(m) for m in stored["metadatas"]]
    known = {x for r in recipes for x in r["ingredients"] + r["seasonings"]}
    have, exclude, not_spicy, search = parse(req.message, known)
    # "땅콩 빼고"의 땅콩이 "땅콩버터"처럼 재료 이름의 일부일 때도 거름
    part = [x for x in parse_unknown(req.message, known) if any(contains(k, x) for k in known)]
    exclude = list(dict.fromkeys(exclude + part + [ALIASES.get(x, x) for x in req.exclude]))
    have = [x for x in dict.fromkeys(have + [ALIASES.get(x, x) for x in req.have]) if x not in exclude and (x in known or x in GROUPS)]
    blocked = expand_exclude(exclude)

    # 2) 뜻이 가까운 순서로 전체 레시피에 점수 매기기 (임베딩)
    emb = ai.run("embed", model=EMBED_MODEL, input=query_text(search), keep_alive="30m")
    # Chroma의 query는 빠르게 어림잡아 찾는 방식(HNSW)이라 전체를 달라고 해도 몇 개가 빠질 수 있음.
    # 레시피는 많지 않으므로 저장된 벡터를 모두 가져와 직접 계산함. 그래서 하나도 빠지지 않음
    found = sorted(zip(distances(stored["embeddings"], emb["embeddings"][0]), recipes), key=lambda x: x[0])

    # 3) 뺄 재료가 든 레시피는 무조건 제거, 있는 재료를 쓰는 레시피는 점수 추가 (규칙)
    results = []
    for distance, r in found:
        everything = set(r["ingredients"]) | set(r["seasonings"])
        if everything & blocked:
            continue
        if not_spicy and {"매콤한", "얼큰한"} & set(r["tags"]):
            continue
        if req.simple and SIMPLE_TAG not in r["tags"]:
            continue
        if hidden(r, exclude, not_spicy):  # "칵테일새우", "전복"처럼 나중에 등록한 새 재료 이름도 거름
            continue
        used = [x for x in have if everything & set(GROUPS.get(x, [x]))]
        r["have"] = [i for i in r["ingredients"] if any(i in GROUPS.get(x, [x]) for x in used)]
        r["missing"] = [i for i in r["ingredients"] if i not in r["have"]]
        r["score"] = round(1 - distance + (INGREDIENT_WEIGHT * len(used) / len(have) if have else 0), 4)
        results.append(r)
    if have and any(r["have"] for r in results):
        results = [r for r in results if r["have"]]
    results = sorted(results, key=lambda r: -r["score"])[:N_RESULTS]

    # 4) 추천 이유 쓰기 (LLM)
    reason_by = "none"
    if results:
        try:
            reasons, reason_by = write_reasons(req.message, results), "llm"
        except Exception as e:
            log.warning("추천 이유 생성 실패, 기본 문장 사용: %s", e)
            reasons, reason_by = [default_reason(r) for r in results], "rule"
        for r, reason in zip(results, reasons):
            r["reason"] = reason
    log.info("recommend 완료 결과=%d개 이유=%s 소요=%.2f초", len(results), reason_by, time.time() - start)
    return {"have": have, "exclude": exclude, "not_spicy": not_spicy,
            "simple": req.simple, "reason_by": reason_by, "recipes": results}


@app.post("/api/suggest")
def suggest(req: SuggestRequest):
    """AI가 요리 하나를 새로 제안함. 뺄 재료가 들어 있으면 버리고 한 번만 다시 시킴"""
    start = time.time()
    recipes = load_all(get_collection())
    seasoning_names = {x for r in recipes for x in r["seasonings"]}
    known = seasoning_names | {x for r in recipes for x in r["ingredients"]}
    have, exclude, not_spicy, _ = parse(req.message, known)
    exclude = list(dict.fromkeys(exclude + parse_unknown(req.message, known)
                                 + [ALIASES.get(x, x) for x in req.exclude]))
    have = [x for x in dict.fromkeys(have + [ALIASES.get(x, x) for x in req.have]) if x not in exclude]

    warning = ""
    for attempt in (1, 2):
        try:
            s = write_suggestion(req.message, have, exclude, not_spicy, req.avoid, seasoning_names, warning, req.simple)
        except AIDown:
            raise  # AI 서버가 모두 멈췄으면 다시 시켜도 소용없음
        except Exception as e:
            log.warning("suggest %d번째 시도 실패: %s", attempt, type(e).__name__)  # 내용에는 재료가 섞일 수 있어 종류만 남김
            continue
        bad = violations(s, exclude, not_spicy)
        if bad:
            # 못 먹는 재료는 건강과 관련된 정보라 이름 대신 개수만 남김
            log.warning("suggest %d번째 시도 버림: 뺄 재료 %d개", attempt, len(bad))
            warning = f"방금 답에 {', '.join(bad)}이(가) 들어 있어 버렸습니다. 완전히 다른 요리를 제안하세요."
            continue
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", json.dumps(s, ensure_ascii=False)):
            log.warning("suggest %d번째 시도 버림: 외국어가 섞임", attempt)
            warning = "일본어와 한자를 쓰지 말고 한글로만 쓰세요."
            continue
        if req.simple and (s["minutes"] > SIMPLE_MINUTES or len(s["ingredients"]) > SIMPLE_INGREDIENTS
                           or any("오븐" in x for x in s["steps"])):
            log.warning("suggest %d번째 시도 버림: 자취 요리 기준에 맞지 않음", attempt)
            warning = f"방금 답은 {SIMPLE_MINUTES}분이나 주재료 {SIMPLE_INGREDIENTS}개를 넘거나 오븐을 썼습니다. 더 간단한 요리를 제안하세요."
            continue
        if s["name"].replace(" ", "") in {x.replace(" ", "") for x in req.avoid}:
            log.warning("suggest %d번째 시도 버림: 이미 나온 요리 %s", attempt, s["name"])
            warning = f"{s['name']}은(는) 이미 나왔습니다. 다른 요리를 제안하세요."
            continue
        words = {w for x in have for w in [x, *GROUPS.get(x, []), *WIDE.get(x, [])]}
        s["have"] = [i for i in s["ingredients"] if i in req.message or any(contains(i, w) for w in words)]
        s["missing"] = [i for i in s["ingredients"] if i not in s["have"]]
        # 출처는 AI에게 묻지 않고 코드가 적음. 물으면 없는 책이나 주소를 지어낼 수 있음
        s["source"] = f"AI({LLM_MODEL})가 생성, 참고한 외부 문서 없음"
        log.info("suggest 완료 시도=%d 소요=%.2f초", attempt, time.time() - start)
        return {"have": have, "exclude": exclude, "not_spicy": not_spicy, "simple": req.simple, "source": "ai", "recipe": s}
    log.warning("suggest 실패 소요=%.2f초", time.time() - start)
    raise HTTPException(status_code=502, detail="AI가 조건에 맞는 요리를 만들지 못했습니다.")


@app.post("/api/proposals")
def create_proposal(item: Proposal):
    """사용자의 레시피 제안을 승인 대기로 저장함. AI를 부르지 않아 Ollama가 멈춰도 받을 수 있음"""
    box = get_proposals()
    if box.count() >= MAX_PROPOSALS:
        raise HTTPException(status_code=429, detail="승인을 기다리는 제안이 너무 많습니다.")
    now = datetime.now(timezone(timedelta(hours=9)))
    p = item.model_dump()
    for key in ("ingredients", "seasonings"):  # 달걀 → 계란처럼 우리 레시피의 재료 이름으로 맞춤
        p[key] = list(dict.fromkeys(ALIASES.get(x, x) for x in p[key]))
    p["id"] = f"u{now:%y%m%d}-{secrets.token_hex(3)}"  # 승인하면 그대로 레시피 ID가 됨
    p["created_at"] = f"{now:%Y-%m-%d %H:%M}"
    # 검색에 쓰지 않으므로 벡터 자리에는 뜻 없는 값을 넣음
    box.add(ids=[p["id"]], embeddings=[[1.0]], metadatas=[{"proposal": json.dumps(p, ensure_ascii=False)}])
    log.info("제안 접수 id=%s", p["id"])
    return {"id": p["id"], "status": "pending"}


# ── 회원 기능 (로그인 뒤에는 X-User-Token 헤더 필요) ────
@app.post("/api/auth/signup")
def signup(req: SignupRequest):
    accounts.register(req.username, req.password)
    log.info("회원가입 완료")
    return {"username": req.username}


@app.post("/api/auth/login")
def login(req: LoginRequest):
    return {"username": req.username, "token": accounts.login(req.username, req.password)}


@app.post("/api/auth/logout")
def logout(x_user_token: str = Header(default="")):
    accounts.logout(x_user_token)
    return {"status": "ok"}


@app.get("/api/auth/me")
def me(x_user_token: str = Header(default="")):
    user = accounts.current(x_user_token)
    return {"username": user["username"], "created_at": user["created_at"]}


@app.post("/api/auth/password")
def change_password(req: PasswordRequest, x_user_token: str = Header(default="")):
    return {"token": accounts.change_password(x_user_token, req.old, req.new)}


@app.get("/api/auth/cannot-eat")
def get_cannot_eat(x_user_token: str = Header(default="")):
    """본인의 못 먹는 재료. 토큰의 주인 것만 다루므로 아이디를 받지 않음"""
    return {"items": cannot_eat(accounts.current(x_user_token))}


@app.put("/api/auth/cannot-eat")
def save_cannot_eat(req: CannotEatRequest, x_user_token: str = Header(default="")):
    return {"items": accounts.set_cannot_eat(x_user_token, req.items)}


# ── 관리자 기능 (X-Admin-Token 헤더 필요) ─────────────
@app.get("/api/recipes")
def list_recipes(x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    recipes = sorted(load_all(get_collection()), key=lambda r: r["id"])
    return {"count": len(recipes), "recipes": recipes}


@app.post("/api/recipes")
def save_recipes(items: list[Recipe], x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    if not items:
        raise HTTPException(status_code=400, detail="저장할 레시피가 없습니다.")
    data = list({i.id: i.model_dump() for i in items}.values())  # 같은 ID가 두 번 오면 마지막 것만
    emb = ai.run("embed", model=EMBED_MODEL, input=[doc_text(r) for r in data], keep_alive="30m")
    get_collection().upsert(ids=[r["id"] for r in data], documents=[doc_text(r) for r in data],
                            embeddings=emb["embeddings"],
                            metadatas=[{"recipe": json.dumps(r, ensure_ascii=False)} for r in data])
    log.info("레시피 저장 %d개", len(data))
    return {"saved": len(data)}


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: str, x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    collection = get_collection()
    if not collection.get(ids=[recipe_id])["ids"]:
        raise HTTPException(status_code=404, detail="없는 레시피 ID입니다.")
    collection.delete(ids=[recipe_id])
    log.info("레시피 삭제 id=%s", recipe_id)
    return {"deleted": recipe_id}


def need_proposal(proposal_id):
    box = get_proposals()
    if not box.get(ids=[proposal_id])["ids"]:
        raise HTTPException(status_code=404, detail="이미 처리했거나 없는 제안입니다.")
    return box


@app.get("/api/proposals")
def list_proposals(x_admin_token: str = Header(default="")):
    """승인 대기 목록. 제안마다 관리자가 확인할 점(checks)을 코드가 찾아 붙임"""
    check_admin(x_admin_token)
    recipes = load_all(get_collection())
    items = [json.loads(m["proposal"]) for m in get_proposals().get(include=["metadatas"])["metadatas"]]
    items.sort(key=lambda p: (p["created_at"], p["id"]))
    return {"count": len(items), "proposals": [{**p, "checks": check_proposal(p, recipes)} for p in items]}


@app.post("/api/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: str, item: Recipe, x_admin_token: str = Header(default="")):
    """관리자가 고친 내용(item)을 레시피로 저장하고 대기 목록에서 지움"""
    check_admin(x_admin_token)
    box = need_proposal(proposal_id)
    save_recipes([item.model_copy(update={"id": proposal_id})], x_admin_token)  # 저장에 실패하면 제안은 그대로 남음
    box.delete(ids=[proposal_id])
    log.info("제안 승인 id=%s", proposal_id)
    return {"approved": proposal_id}


@app.delete("/api/proposals/{proposal_id}")
def reject_proposal(proposal_id: str, x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    need_proposal(proposal_id).delete(ids=[proposal_id])
    log.info("제안 거절 id=%s", proposal_id)
    return {"rejected": proposal_id}


@app.get("/api/users")
def list_users(x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    users = accounts.list()
    return {"count": len(users), "users": users}


@app.get("/api/users/export")
def export_users(x_admin_token: str = Header(default="")):
    """백업용. 비밀번호 해시가 들어 있으므로 화면이나 로그에 내보내지 않음"""
    check_admin(x_admin_token)
    users = accounts.export()
    log.info("회원 내보내기 %d명", len(users))
    return {"count": len(users), "users": users}


@app.post("/api/users/restore")
def restore_users(items: Any = Body(), x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    try:
        users = user_backups.validate_python(items)
    except ValidationError:
        # FastAPI의 기본 오류는 보낸 값(해시)을 그대로 돌려주므로, 여기서 직접 확인하고 값은 알리지 않음
        raise HTTPException(status_code=422, detail="회원 백업 형식이 올바르지 않습니다.") from None
    saved = accounts.restore([u.model_dump() for u in users])
    log.info("회원 되살리기 %d명", saved)
    return {"saved": saved}


@app.post("/api/users/{username}/status")
def set_user_status(username: str, req: StatusRequest, x_admin_token: str = Header(default="")):
    """이용 정지 또는 해제. 정지하면 로그인도 바로 풀림"""
    check_admin(x_admin_token)
    accounts.set_disabled(username, req.disabled)
    log.info("회원 상태 변경 id=%s 정지=%s", username, req.disabled)
    return {"username": username, "disabled": req.disabled}


@app.post("/api/users/{username}/reset-password")
def reset_user_password(username: str, x_admin_token: str = Header(default="")):
    """임시 비밀번호를 만들어 한 번만 알려 줌"""
    check_admin(x_admin_token)
    password = accounts.reset_password(username)
    log.info("회원 비밀번호 초기화 id=%s", username)
    return {"username": username, "password": password}


@app.delete("/api/users/{username}")
def delete_user(username: str, x_admin_token: str = Header(default="")):
    check_admin(x_admin_token)
    accounts.delete(username)
    log.info("회원 삭제 id=%s", username)
    return {"deleted": username}
