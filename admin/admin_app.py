import os, hmac, json
import requests
import streamlit as st
from admin_look import CSS, recipe_table
import server_history, server_status

API_URL = os.environ.get("API_URL", "http://localhost:8000")
HEADERS = {"X-Admin-Token": os.environ.get("ADMIN_API_TOKEN", "")}

# 로그인한 뒤에는 표와 입력칸이 넓게 보이도록 화면 폭을 다 씀. 색과 글꼴은 .streamlit/config.toml과 admin_look.py에 있음
st.set_page_config(page_title="레시피 관리자", page_icon=":material/kitchen:",
                   layout="wide" if st.session_state.get("login") else "centered")
st.html(CSS)


def call(method, path, **kwargs):
    # recipe-api 호출. 연결 실패나 오류 응답이면 화면에 알리고 None을 돌려줌
    try:
        r = requests.request(method, f"{API_URL}{path}", headers=HEADERS, timeout=180, **kwargs)
    except requests.RequestException:
        st.error("API 서버에 연결할 수 없습니다.")
        return None
    if r.status_code != 200:
        st.error(f"API 오류 {r.status_code}: {r.text}")
        return None
    return r.json()


def split(text, sep=","):
    return [x.strip() for x in text.split(sep) if x.strip()]


# ── 관리자 로그인 ─────────────────────────────────
if "login" not in st.session_state:
    st.session_state.login = False
if not st.session_state.login:
    st.title("관리자 로그인")
    pw = st.text_input("비밀번호", type="password")
    if st.button("로그인", type="primary"):
        if hmac.compare_digest(pw.encode(), os.environ["ADMIN_PASSWORD"].encode()):
            st.session_state.login = True
            st.rerun()
        else:
            st.error("비밀번호가 틀렸습니다.")
    st.stop()

st.sidebar.html('<div class="brand">레시피 관리자</div>')
menu = st.sidebar.radio("메뉴", ["레시피 등록·수정", "사용자 제안 확인", "레시피 목록·삭제", "파일로 한꺼번에 등록", "회원 관리", "서비스 상태"],
                        label_visibility="collapsed")
st.title(menu)

if menu == "레시피 등록·수정":
    data = call("GET", "/api/recipes")
    if data is None:
        st.stop()
    old = {r["id"]: r for r in data["recipes"]}
    pick = st.selectbox("고칠 레시피", ["(새로 만들기)"] + list(old),
                        format_func=lambda x: f"{x} {old[x]['name']}" if x in old else x)
    r = old.get(pick, {})
    with st.form(f"form_{pick}"):
        left, right = st.columns(2, gap="medium")
        rid = left.text_input("ID (영문 소문자, 숫자)", r.get("id", ""), disabled=bool(r))
        name = left.text_input("이름", r.get("name", ""))
        ingredients = right.text_input("주재료 (쉼표로 구분)", ", ".join(r.get("ingredients", [])))
        seasonings = right.text_input("양념 (쉼표로 구분)", ", ".join(r.get("seasonings", [])))
        tags = left.text_input("특징 (쉼표로 구분, 매우면 '매콤한', 자취 요리면 '자취생'을 꼭 넣기)", ", ".join(r.get("tags", [])))
        minutes = right.number_input("걸리는 시간(분). 모르면 비워 두기", 1, 600, r.get("minutes", 20))
        desc = st.text_input("한 줄 소개", r.get("desc", ""))
        steps = st.text_area("만드는 법 (한 줄에 한 단계)", "\n".join(r.get("steps", [])), height=160)
        source = st.text_input("출처 (책 이름이나 웹 주소. 직접 썼으면 '직접 작성')", r.get("source", ""), max_chars=200)
        if st.form_submit_button("저장", type="primary"):
            item = {"id": r.get("id", rid.strip()), "name": name.strip(), "ingredients": split(ingredients),
                    "seasonings": split(seasonings), "tags": split(tags), "minutes": minutes,
                    "desc": desc.strip(), "steps": split(steps, "\n"),
                    "source": source.strip()}
            if not item["source"]:
                st.error("출처를 적으세요.")
            elif not r and item["id"] in old:
                st.error("이미 있는 ID입니다. 위에서 그 레시피를 골라 고치세요.")
            elif call("POST", "/api/recipes", json=[item]):
                st.success(f"{item['name']} 저장 완료")
elif menu == "사용자 제안 확인":
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    data = call("GET", "/api/proposals")
    if data is None:
        st.stop()
    st.metric("승인 대기", data["count"])
    if not data["proposals"]:
        st.info("기다리는 제안이 없습니다.")
        st.stop()
    waiting = {p["id"]: p for p in data["proposals"]}
    p = waiting[st.selectbox("확인할 제안", list(waiting),
                             format_func=lambda x: f"{waiting[x]['name']} ({waiting[x]['created_at']})")]
    if p["checks"]:
        st.warning("확인할 점\n" + "\n".join(f"- {c}" for c in p["checks"]))
    st.caption("내용을 읽고 틀린 곳을 고친 뒤 승인하세요. 재료가 빠지면 '새우 빼고' 같은 조건이 틀릴 수 있습니다.")
    with st.form(f"proposal_{p['id']}", enter_to_submit=False):
        left, right = st.columns(2, gap="medium")
        name = left.text_input("이름", p["name"])
        ingredients = right.text_input("주재료 (쉼표로 구분)", ", ".join(p["ingredients"]))
        seasonings = right.text_input("양념 (쉼표로 구분)", ", ".join(p["seasonings"]))
        tags = left.text_input("특징 (쉼표로 구분, 매우면 '매콤한', 자취 요리면 '자취생'을 꼭 넣기)", placeholder="예: 매콤한, 국물")
        minutes = st.number_input("걸리는 시간(분). 모르면 비워 두기", 1, 600, p["minutes"])
        desc = st.text_input("한 줄 소개", p["desc"])
        steps = st.text_area("만드는 법 (한 줄에 한 단계)", "\n".join(p["steps"]), height=160)
        source = st.text_input("출처", f"사용자 제안 (참고: {p['reference']})" if p["reference"] else "사용자 제안", max_chars=200)
        ok, no = st.columns(2)
        approve = ok.form_submit_button("승인하고 레시피로 등록", type="primary", width="stretch")
        reject = no.form_submit_button("거절하고 지우기", width="stretch")
    if approve:
        item = {"id": p["id"], "name": name.strip(), "ingredients": split(ingredients), "seasonings": split(seasonings),
                "tags": split(tags), "minutes": minutes, "desc": desc.strip(), "steps": split(steps, "\n"),
                "source": source.strip()}
        if not all(item[k] for k in ("name", "ingredients", "tags", "desc", "steps", "source")):
            st.error("양념과 시간을 뺀 모든 칸을 채우세요. 특징은 추천에 쓰입니다.")
        elif call("POST", f"/api/proposals/{p['id']}/approve", json=item):
            st.session_state.notice = f"{item['name']} 승인 완료. 이제 추천에 나옵니다."
            st.rerun()
    if reject and call("DELETE", f"/api/proposals/{p['id']}"):
        st.session_state.notice = f"{p['name']} 제안을 거절했습니다."
        st.rerun()
elif menu == "레시피 목록·삭제":
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    data = call("GET", "/api/recipes")
    if data:
        find = st.text_input("찾기", placeholder="이름이나 재료를 적으세요. 예: 두부")
        found = [r for r in data["recipes"] if find.strip() in " ".join([r["name"], *r["ingredients"], *r["tags"]])]
        st.caption(f"등록된 레시피 {data['count']}개" + (f" 중 {len(found)}개" if find.strip() else ""))
        st.html(recipe_table(found))
        names = {r["id"]: r["name"] for r in data["recipes"]}
        if names:
            target = st.selectbox("삭제할 레시피", list(names), format_func=lambda x: f"{x} {names[x]}")
            if st.button("선택한 레시피 삭제") and call("DELETE", f"/api/recipes/{target}"):
                st.session_state.notice = f"{names[target]} 삭제 완료"
                st.rerun()  # 목록과 개수를 새로 그림
elif menu == "파일로 한꺼번에 등록":
    file = st.file_uploader("recipes.json 파일", type="json")
    if file and st.button("모두 등록"):
        try:
            items = json.load(file)
        except ValueError:
            st.error("JSON 형식이 아닙니다.")
            st.stop()
        with st.spinner("임베딩을 만드는 중입니다..."):
            res = call("POST", "/api/recipes", json=items)
        if res:
            st.success(f"{res['saved']}개 저장 완료")
elif menu == "회원 관리":
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    if "temp_password" in st.session_state:
        username, password = st.session_state.pop("temp_password")
        st.warning(f"{username} 회원의 임시 비밀번호입니다. 지금 한 번만 보이니 본인에게 전하고, "
                   "로그인한 뒤 비밀번호를 바꾸라고 알려 주세요.")
        st.code(password, language=None)
    data = call("GET", "/api/users")
    if data is None:
        st.stop()
    st.metric("회원 수", data["count"])
    if not data["users"]:
        st.info("가입한 회원이 없습니다.")
        st.stop()
    st.dataframe([{"아이디": u["username"], "가입한 때": u["created_at"],
                   "상태": "정지" if u["disabled"] else "잠김(비밀번호 오류)" if u["locked"] else "정상"}
                  for u in data["users"]], hide_index=True)
    users = {u["username"]: u for u in data["users"]}
    target = st.selectbox("관리할 회원", list(users))
    disabled = users[target]["disabled"]
    if st.button("정지 해제" if disabled else "이용 정지"):
        if call("POST", f"/api/users/{target}/status", json={"disabled": not disabled}):
            st.session_state.notice = f"{target} 회원을 " + ("정지 해제했습니다." if disabled else "정지했습니다.")
            st.rerun()
    if st.button("임시 비밀번호 발급"):
        res = call("POST", f"/api/users/{target}/reset-password")
        if res:
            st.session_state.temp_password = (target, res["password"])
            st.rerun()
    sure = st.checkbox("삭제하면 되돌릴 수 없음을 확인했습니다.", key=f"sure_{target}")
    if st.button("회원 삭제", disabled=not sure) and call("DELETE", f"/api/users/{target}"):
        st.session_state.notice = f"{target} 회원을 삭제했습니다."
        st.rerun()
elif menu == "서비스 상태":
    server_status.show()
    server_history.show()
    st.subheader("추천 API")
    for path in ["/api/healthz", "/api/readyz"]:
        try:
            r = requests.get(f"{API_URL}{path}", timeout=10)
            st.write(f"{path} → {r.status_code} {r.text}")
        except requests.RequestException:
            st.error(f"{path} → 연결 실패")
    st.subheader("AI 서버")
    data = call("GET", "/api/ai-status")
    if data:
        for name, ok in data["servers"].items():
            st.write(f"{'기본' if name == 'main' else '예비'} AI ({name}) → {'응답함' if ok else '응답 없음'}")
        if data["all_down"]:
            st.error("AI 서버가 모두 멈췄습니다. 추천과 AI 제안을 쓸 수 없습니다.")
