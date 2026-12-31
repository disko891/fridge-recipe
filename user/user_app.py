import os, re
import requests
import streamlit as st
from images import dish_image, with_icon

API_URL = os.environ.get("API_URL", "http://localhost:8000")

st.set_page_config(page_title="냉장고 레시피", page_icon=":material/kitchen:", layout="wide")

# 줄바꿈과 재료 그림 크기 맞추기
st.html("""<style>
.stMainBlockContainer {padding-top: 3rem; word-break: keep-all;}
[data-testid="stMarkdownContainer"] p img {height: 1.4em; max-height: none; width: auto; vertical-align: -0.3em; display: inline;}
</style>""")


@st.cache_data(ttl=60)
def ingredient_names():
    r = requests.get(f"{API_URL}/api/ingredients", timeout=10)
    r.raise_for_status()
    data = r.json()
    return data["ingredients"], data["groups"]


AI_DOWN = "지금 AI가 응답하지 않아 추천할 수 없습니다. 잠시 후 다시 시도하세요."  # API가 503을 돌려줄 때
RESULT_KEYS = ("result", "question", "auto", "ai", "ai_names")  # 화면에 남는 추천 결과. auto는 자동으로 뺀 재료


def clear_results():
    for key in RESULT_KEYS:
        st.session_state.pop(key, None)


def recommend(body):
    with st.spinner("레시피를 고르는 중입니다..."):
        try:
            r = requests.post(f"{API_URL}/api/recommend", json=body, timeout=180)
        except requests.RequestException:
            st.error("API 서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")
            st.stop()
    if r.status_code == 503:
        st.error(AI_DOWN)
        st.stop()
    if r.status_code != 200:
        st.error(f"API 오류 {r.status_code}")
        st.stop()
    return r.json()


def suggest(body, shown):
    """AI에게 새 요리를 물어봄. 실패해도 위의 추천은 그대로 두고 안내만 함"""
    with st.spinner("AI가 새 요리를 생각하는 중입니다. 조금 걸릴 수 있습니다..."):
        try:
            r = requests.post(f"{API_URL}/api/suggest", json={**body, "avoid": shown[-20:]}, timeout=180)
        except requests.RequestException:
            st.error("AI 제안을 받지 못했습니다. 위의 추천은 그대로 쓸 수 있습니다.")
            return None
    if r.status_code == 502:
        st.warning("AI가 조건에 맞는 요리를 만들지 못했습니다. 한 번 더 눌러 보세요.")
        return None
    if r.status_code == 503:
        st.error(AI_DOWN)
        return None
    if r.status_code != 200:
        st.error(f"AI 제안 오류 {r.status_code}")
        return None
    return r.json()


def picture(name, width):
    # st.image는 그림을 Pod 하나의 메모리에만 두어, Pod가 2개면 깨질 수 있음. 모든 Pod에 있는 static 폴더의 주소를 바로 씀
    st.html(f'<img src="app/{dish_image(name)}" width="{width}" alt="">')


def ingredients_line(recipe):
    st.markdown(" ".join([f":green-badge[{with_icon(x)} 있음]" for x in recipe["have"]]
                         + [f":orange-badge[{with_icon(x)} 필요]" for x in recipe["missing"]]))


def ai_section(body, shown):
    """저장된 레시피와 섞이지 않게 맨 아래에 따로 보여 주는 AI 제안"""
    st.divider()
    st.subheader("AI에게 다른 요리도 물어보기")
    st.caption("위의 추천은 저장된 레시피에서 골랐습니다. 아래는 AI가 자기 지식으로 새로 만든 제안입니다. "
               "다시 누르면 다른 요리를 제안합니다.")
    old = st.session_state.get("ai")
    if st.button("AI에게 물어보기", icon=":material/smart_toy:"):
        saved = load_cannot_eat()
        if set(saved) != set(st.session_state["auto"]):
            # 추천받은 뒤에 로그인했거나 다른 곳에서 재료를 바꿈. 위의 추천에 못 먹는 재료가 있을 수 있어 지움
            clear_results()
            st.session_state["warning"] = "저장한 못 먹는 재료가 추천받을 때와 다릅니다. 추천을 다시 받아 주세요."
            st.rerun()
        seen = st.session_state.setdefault("ai_names", [])
        new = suggest(add_exclude(body, saved), shown + seen)
        if new:
            st.session_state["ai"] = old = new
            seen.append(new["recipe"]["name"])
    if not old:
        return
    recipe = old["recipe"]
    with st.container(border=True):
        st.warning("AI가 만든 제안입니다. 저장된 레시피가 아니니 재료와 조리법을 직접 확인하세요.",
                   icon=":material/warning:")
        left, right = st.columns([3, 2], gap="large")
        with left:
            picture(recipe["name"], 88)
            st.markdown(f"#### {recipe['name']}")
            st.write(recipe["desc"])
            ingredients_line(recipe)
            for line in excluded_lines(old["exclude"]):
                st.caption(line)
        with right:
            st.metric("AI가 예상한 시간", f"{recipe['minutes']}분")
            st.markdown("**만드는 법**")
            method(recipe)


def time_text(recipe):
    """걸리는 시간. 자료에 시간이 없는 레시피는 지어내지 않고 정보 없음으로 보여 줌"""
    return f"{recipe['minutes']}분" if recipe.get("minutes") else "정보 없음"


def method(recipe):
    st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(recipe["steps"], 1)))
    if recipe["seasonings"]:
        st.caption("양념: " + ", ".join(recipe["seasonings"]))
    st.caption("출처: " + recipe.get("source", "출처 미기록"))


def split(text, sep=","):
    return [x.strip() for x in text.split(sep) if x.strip()]


@st.dialog("레시피 제안하기", width="large")
def propose():
    """사용자가 아는 레시피를 보냄. 바로 추천에 나오지 않고 관리자의 승인을 기다림"""
    if st.session_state.get("proposed"):
        st.success(f"'{st.session_state.pop('proposed')}' 제안을 보냈습니다. 관리자가 확인하고 승인하면 추천에 나옵니다.")
        return
    st.caption("보낸 레시피는 관리자가 확인한 뒤에 추천에 나옵니다. 이름이나 연락처 같은 개인정보는 적지 마세요.")
    with st.form("proposal", border=False, enter_to_submit=False):
        name = st.text_input("요리 이름", max_chars=40)
        desc = st.text_input("한 줄 소개", max_chars=200, placeholder="예: 묵은지로 끓이는 얼큰한 국")
        ingredients = st.text_input("주재료 (쉼표로 구분, 양은 빼고 이름만)", placeholder="예: 김치, 두부, 대파")
        seasonings = st.text_input("양념 (쉼표로 구분)", placeholder="예: 국간장, 참기름")
        steps = st.text_area("만드는 법 (한 줄에 한 단계)", height=140)
        minutes = st.number_input("걸리는 시간(분). 모르면 비워 두기", 1, 600, None)
        reference = st.text_input("참고한 책이나 웹 주소 (직접 만든 요리면 비워 두기)", max_chars=150)
        st.caption("알레르기가 있는 사람을 위해, 들어가는 재료를 빠짐없이 적어 주세요.")
        if not st.form_submit_button("제안 보내기", type="primary"):
            return
    body = {"name": name, "desc": desc, "ingredients": split(ingredients), "seasonings": split(seasonings),
            "steps": split(steps, "\n"), "minutes": minutes, "reference": reference}
    if not (name.strip() and desc.strip() and body["ingredients"] and body["steps"]):
        st.error("요리 이름, 한 줄 소개, 주재료, 만드는 법을 모두 적어 주세요.")
        return
    try:
        r = requests.post(f"{API_URL}/api/proposals", json=body, timeout=30)
    except requests.RequestException:
        st.error("API 서버에 연결할 수 없습니다. 잠시 후 다시 보내 주세요.")
        return
    if r.status_code == 200:
        st.session_state["proposed"] = name.strip()
        st.rerun(scope="fragment")  # 입력칸을 치우고 완료 안내만 보여 줌
    elif r.status_code == 422:
        st.error("너무 긴 칸이 있습니다. 재료는 20개까지 하나에 30자, 만드는 법은 15줄까지 한 줄에 200자로 적어 주세요.")
    elif r.status_code == 429:
        st.error("승인을 기다리는 제안이 많아 지금은 받을 수 없습니다. 나중에 다시 보내 주세요.")
    else:
        st.error(f"API 오류 {r.status_code}")


def auth(method, path, body=None):
    """회원 API를 부름. 연결할 수 없으면 None"""
    try:
        return requests.request(method, f"{API_URL}/api/auth/{path}", json=body, timeout=30,
                                headers={"X-User-Token": st.session_state.get("token", "")})
    except requests.RequestException:
        return None


def auth_error(r):
    if r is None:
        st.error("API 서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요.")
    elif r.status_code == 422:
        st.error("입력한 내용의 길이나 글자를 확인하세요.")
    elif r.status_code in (401, 403, 409, 429):
        st.error(r.json()["detail"])
    else:
        st.error(f"API 오류 {r.status_code}")


def forget_user():
    """로그인 정보와 화면에 남은 결과를 지움. 같은 컴퓨터를 쓰는 다음 사람에게 보이지 않게 함"""
    clear_results()
    for key in ("token", "username"):
        st.session_state.pop(key, None)


def start_login(username, password):
    r = auth("POST", "login", {"username": username, "password": password})
    if r is None or r.status_code != 200:
        auth_error(r)
        return
    st.session_state["token"], st.session_state["username"] = r.json()["token"], r.json()["username"]
    st.rerun()


@st.dialog("로그인")
def login_dialog():
    with st.form("login", border=False):
        username = st.text_input("아이디", max_chars=20, autocomplete="username")
        password = st.text_input("비밀번호", type="password", max_chars=64, autocomplete="current-password")
        go = st.form_submit_button("로그인", type="primary", width="stretch")
    st.caption("비밀번호를 잊었으면 관리자에게 임시 비밀번호를 요청하세요.")
    if go:
        if username.strip() and password:
            start_login(username.strip().lower(), password)
        else:
            st.error("아이디와 비밀번호를 적어 주세요.")


def new_password_error(password, again):
    if not 8 <= len(password) <= 64:
        return "비밀번호는 8자 이상 64자 이하로 적어 주세요."
    if password != again:
        return "비밀번호 확인이 다릅니다."


@st.dialog("회원가입")
def signup_dialog():
    with st.form("signup", border=False):
        username = st.text_input("아이디 (영문 소문자, 숫자, 밑줄로 4~20자)", max_chars=20, autocomplete="username")
        password = st.text_input("비밀번호 (8자 이상)", type="password", max_chars=64, autocomplete="new-password")
        again = st.text_input("비밀번호 확인", type="password", max_chars=64, autocomplete="new-password")
        go = st.form_submit_button("가입하기", type="primary", width="stretch")
    st.caption("아이디에 이름이나 전화번호 같은 개인정보를 쓰지 마세요.")
    st.caption("연결이 암호화되지 않으니 다른 곳에서 쓰는 비밀번호는 쓰지 마세요.")
    if not go:
        return
    username = username.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{4,20}", username):
        st.error("아이디는 영문 소문자, 숫자, 밑줄로 4~20자를 적어 주세요.")
    elif error := new_password_error(password, again):
        st.error(error)
    else:
        r = auth("POST", "signup", {"username": username, "password": password})
        if r is not None and r.status_code == 200:
            start_login(username, password)
        else:
            auth_error(r)


@st.dialog("비밀번호 바꾸기")
def password_dialog():
    with st.form("password", border=False):
        old = st.text_input("지금 비밀번호", type="password", max_chars=64, autocomplete="current-password")
        new = st.text_input("새 비밀번호 (8자 이상)", type="password", max_chars=64, autocomplete="new-password")
        again = st.text_input("새 비밀번호 확인", type="password", max_chars=64, autocomplete="new-password")
        go = st.form_submit_button("바꾸기", type="primary", width="stretch")
    if not go:
        return
    if not old:
        st.error("지금 비밀번호를 적어 주세요.")
    elif error := new_password_error(new, again):
        st.error(error)
    else:
        r = auth("POST", "password", {"old": old, "new": new})
        if r is not None and r.status_code == 200:
            st.session_state["token"] = r.json()["token"]
            st.session_state["notice"] = "비밀번호를 바꿨습니다."
            st.rerun()
        else:
            auth_error(r)


def load_cannot_eat():
    """저장한 못 먹는 재료. 불러오지 못하면 빼지 않은 채로 추천하지 않도록 여기서 멈춤"""
    if "token" not in st.session_state:
        return []
    r = auth("GET", "cannot-eat")
    if r is not None and r.status_code == 401:
        forget_user()
        st.session_state["warning"] = LOGIN_LOST
        st.rerun()
    if r is None or r.status_code != 200:
        st.error("저장한 못 먹는 재료를 불러오지 못해 멈췄습니다. 그 재료가 든 요리가 나올 수 있기 때문입니다. "
                 "잠시 후 다시 시도하세요.")
        st.stop()
    return r.json()["items"]


def add_exclude(body, saved):
    return {**body, "exclude": list(dict.fromkeys(body["exclude"] + saved))}


def excluded_lines(exclude):
    auto = st.session_state["auto"]
    other = [x for x in exclude if x not in auto]
    return (["뺀 재료: " + ", ".join(other)] if other else []) + (["자동으로 뺀 재료: " + ", ".join(auto)] if auto else [])


@st.dialog("못 먹는 재료")
def cannot_eat_dialog(options, saved):
    st.caption("저장하면 추천받을 때와 AI에게 물어볼 때 자동으로 뺍니다. 관리자 회원 목록에는 보이지 않습니다.")
    with st.form("cannot_eat", border=False):
        # 레시피가 지워져 목록에서 빠진 재료도 저장돼 있으면 계속 보여 줌
        items = st.multiselect("못 먹는 재료 (20개까지)", list(dict.fromkeys(options + saved)), saved,
                               max_selections=20, placeholder="골라 주세요")
        go = st.form_submit_button("저장", type="primary", width="stretch")
    st.caption("목록에 없는 재료는 추천받을 때 문장에 \"땅콩 빼고\"처럼 적어 주세요.")
    if not go:
        return
    r = auth("PUT", "cannot-eat", {"items": items})
    if r is not None and r.status_code == 200:
        clear_results()
        st.session_state["notice"] = "못 먹는 재료를 저장했습니다."
        st.rerun()
    auth_error(r)


LOGIN_LOST = "로그인이 풀려 못 먹는 재료를 자동으로 뺄 수 없습니다. 다시 로그인한 뒤 추천받으세요."


def account_section(options):
    """로그인 칸. 이번에 로그인이 풀렸으면 True를 돌려줌"""
    lost = False
    if "token" in st.session_state:
        # 관리자가 정지하거나 삭제했으면 바로 로그아웃함. 연결 오류일 때는 그대로 둠
        r = auth("GET", "me")
        if r is not None and r.status_code == 401:
            forget_user()
            lost = True
            st.warning("로그인이 풀렸습니다. 다시 로그인해 주세요.")
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    left, right = st.columns(2)
    if "token" in st.session_state:
        st.caption(f"{st.session_state['username']} 님으로 로그인했습니다.")
        if left.button("로그아웃", width="stretch"):
            auth("POST", "logout")
            forget_user()
            st.rerun()
        if right.button("비밀번호 변경", width="stretch"):
            password_dialog()
        if st.button("못 먹는 재료", icon=":material/no_food:", width="stretch"):
            cannot_eat_dialog(options, load_cannot_eat())
    else:
        if left.button("로그인", width="stretch"):
            login_dialog()
        if right.button("회원가입", width="stretch"):
            signup_dialog()
        st.caption("로그인하지 않으면 저장한 못 먹는 재료가 자동으로 빠지지 않습니다. 새로 고침하면 다시 로그인해 주세요.")
    return lost


# ── 왼쪽: 입력 ─────────────────────────────────────
try:
    names, groups = ingredient_names()
except requests.RequestException:
    names, groups = [], []

with st.sidebar:
    st.header("냉장고 레시피")
    login_lost = account_section(groups + names)
    st.divider()
    with st.form("ask", border=False):
        message = st.text_area("무엇이 있고, 어떤 게 먹고 싶으세요?", placeholder="예: 계란이랑 김치 있어, 매콤한 거", max_chars=300, height=100)
        have = st.multiselect("있는 재료 (선택)", names, placeholder="골라 주세요")
        exclude = st.multiselect("뺄 재료 (선택)", groups + names, placeholder="골라 주세요")
        go = st.form_submit_button("추천받기", type="primary", width="stretch")
    st.caption("알레르기가 있으면 제품 성분표를 직접 확인하세요. 레시피에 적지 않은 성분은 거를 수 없습니다.")
    st.divider()
    if st.button("레시피 제안하기", icon=":material/edit_note:", width="stretch"):
        propose()

# ── 오른쪽: 결과 ───────────────────────────────────
if "warning" in st.session_state:
    st.warning(st.session_state.pop("warning"))
if go:
    clear_results()
    if login_lost:  # 로그인하지 않은 추천으로 넘어가면 못 먹는 재료가 나올 수 있으므로 멈춤
        st.error(LOGIN_LOST)
        st.stop()
    if not message.strip() and not have:
        st.warning("문장을 적거나 있는 재료를 골라 주세요.")
        st.stop()
    st.session_state["question"] = {"message": message.strip() or ", ".join(have) + " 있어", "have": have, "exclude": exclude}
    st.session_state["auto"] = load_cannot_eat()
    st.session_state["result"] = recommend(add_exclude(st.session_state["question"], st.session_state["auto"]))

data = st.session_state.get("result")
if not data:
    st.title("냉장고에 있는 재료를 알려 주세요")
    st.write("왼쪽 칸에 있는 재료와 먹고 싶은 느낌을 적으면 레시피 3개를 골라 드립니다.")
    st.caption("휴대폰에서는 왼쪽 위의 화살표(>>)를 누르면 입력칸이 열립니다.")
    st.stop()

understood = []
if data["have"]:
    understood.append("있는 재료: " + ", ".join(data["have"]))
understood += excluded_lines(data["exclude"])
if data["not_spicy"]:
    understood.append("맵지 않은 요리만")
if understood:
    st.caption(" / ".join(understood))
if not data["recipes"]:
    st.warning("조건에 맞는 레시피가 없습니다. 뺄 재료를 줄이거나 아래에서 AI에게 물어보세요.")
    ai_section(st.session_state["question"], [])
    st.stop()

best, others = data["recipes"][0], data["recipes"][1:]
with st.container(border=True):
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(":primary[**가장 잘 맞는 요리**]")
        picture(best["name"], 150)
        st.title(best["name"])
        st.write(best["reason"])
        ingredients_line(best)
    with right:
        st.metric("걸리는 시간", time_text(best))
        st.markdown("**만드는 법**")
        method(best)

if others:
    st.subheader("이것도 만들 수 있어요")
    for col, recipe in zip(st.columns(2), others):
        with col.container(border=True, height="stretch"):
            picture(recipe["name"], 88)
            st.markdown(f"#### {recipe['name']}")
            st.caption("걸리는 시간: " + time_text(recipe))
            st.write(recipe["reason"])
            ingredients_line(recipe)
            with st.expander("만드는 법"):
                method(recipe)

ai_section(st.session_state["question"], [r["name"] for r in data["recipes"]])
