"""관리자 화면 모양을 정하는 파일"""
from html import escape
import streamlit as st
from photos import LICENSE, PHOTOS

# 사진 주소의 앞부분. 서버에서는 /admin 아래에서 실행되므로 그 경로를 붙임
BASE = st.get_option("server.baseUrlPath").strip("/")
STATIC = (f"/{BASE}" if BASE else "") + "/app/static"


def recipe_table(recipes):
    """레시피 표. 다른 사람이 제안한 글이 HTML 코드로 실행되지 않게 escape로 바꿈"""
    rows = ""
    for r in recipes:
        pic = ""
        if r["name"] in PHOTOS:
            file, author, url = PHOTOS[r["name"]]
            pic = f'<img src="{STATIC}/photos/{file}" alt="" title="{escape(author)}, CC BY 2.0">'
        minutes = f"{r['minutes']}분" if r["minutes"] else "정보 없음"
        rows += (f'<tr><td class="pic">{pic}</td><td class="name">{escape(r["name"])}<small>{escape(r["id"])}</small></td>'
                 f'<td>{escape(", ".join(r["ingredients"]))}</td><td>{escape(", ".join(r["tags"]))}</td>'
                 f'<td class="num">{minutes}</td><td class="source">{escape(r["source"])}</td></tr>')
    credits = ", ".join(f'<a href="{PHOTOS[r["name"]][2]}" target="_blank">{escape(r["name"])} {escape(PHOTOS[r["name"]][1])}</a>'
                        for r in recipes if r["name"] in PHOTOS)
    credits = f'<details class="credits"><summary>사진 출처</summary>모두 <a href="{LICENSE}" target="_blank">CC BY 2.0</a>, 크기 조정. {credits}</details>' if credits else ""
    return (f'<div class="tablebox"><table><thead><tr><th></th><th>이름</th><th>주재료</th><th>특징</th><th class="num">시간</th><th>출처</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>{credits}')


CSS = """<style>
.stApp header {background: none;}
h1, h2, h3, p, li, td {word-break: keep-all !important;}
[data-testid="stCaptionContainer"] {opacity: 1;}
[data-testid="stCaptionContainer"] p {color: #5A544B; font-size: .95rem;}
.stMainBlockContainer {padding: 2.4rem 3rem 4rem;}
/* 왼쪽 메뉴: 동그라미를 숨기고 글자만 보이게 함 */
[data-testid="stRadioOption"] > div > div:first-child {display: none;}
.stSidebar [data-testid="stElementContainer"], .stSidebar .stRadio, .stSidebar [role="radiogroup"], .stSidebar [role="radiogroup"] > div, .stSidebar [data-testid="stRadioOption"] {width: 100%;}
.stSidebar [role="radiogroup"] {gap: 0;}
.stSidebar [data-testid="stRadioOption"] {padding: .75rem .9rem; margin: 0; cursor: pointer;}
.stSidebar [data-testid="stRadioOption"]:focus-within {outline: 2px solid currentColor; outline-offset: -2px;}
/* 레시피 표 */
.tablebox {overflow-x: auto; max-height: 62vh; overflow-y: auto;}
table {border-collapse: collapse; width: 100%; min-width: 820px; margin: 0;}
thead th {position: sticky; top: 0; text-align: left; padding: .6rem .8rem; font-size: .9rem; z-index: 1;}
td {padding: .45rem .8rem; vertical-align: middle;}
td.pic {width: 92px; padding: .35rem 0;} td.pic img {display: block; width: 84px; height: 56px; object-fit: cover;}
.name small {display: block; font-weight: 400; font-size: .8rem; color: #5A544B;}
.num {text-align: right; white-space: nowrap;} td.source {font-size: .85rem; color: #5A544B;}
.credits {font-size: .82rem; color: #5A544B; margin-top: .6rem; line-height: 1.7;} .credits a {color: inherit;}
.stSidebar .brand {font-weight: 900; font-size: 1.5rem; letter-spacing: -.03em; color: #fff; padding: 0 0 1rem .9rem;}
.stSidebar [data-testid="stRadioOption"] p {color: #fff; font-size: 1.05rem;}
.stSidebar [data-testid="stRadioOption"][data-selected="true"] {background: #fff;}
.stSidebar [data-testid="stRadioOption"][data-selected="true"] p {color: #1F5C3A; font-weight: 900;}
h1 {font-size: 2.9rem !important; letter-spacing: -.045em;}
thead th {background: #fff; box-shadow: inset 0 -2px #16130F;} td {border: 0; border-bottom: 1px solid #D9D5CE;}
table, th {border: 0 !important;} td.name {font-weight: 900; font-size: 1.12rem;}
tbody tr:hover {background: #EEF3EC;}
/* 서버 상태 칸 */
.meters {display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 1.6rem 2.4rem; margin: .2rem 0 1rem;}
.meter {border-top: 2px solid #16130F; padding-top: .6rem;}
.meter h4 {font-size: 1rem; font-weight: 700; margin: 0; padding: 0;}
.meter b {display: block; font-size: 2.3rem; font-weight: 900; letter-spacing: -.03em; line-height: 1.3;}
.meter b.none {font-size: 1.4rem; line-height: 2.1; letter-spacing: 0; color: #5A544B;}
.meter p {font-size: .92rem; margin: .4rem 0 0; color: #5A544B;}
.meter .bar {height: 8px; background: #DCE6DE;} .meter .bar i {display: block; height: 100%; background: #1F5C3A;}
.meter.full .bar {background: #F3D9D5;} .meter.full .bar i {background: #B3261E;} .meter.full p {color: #B3261E; font-weight: 700;}
table.models {min-width: 0;} table.models td {padding: .7rem .8rem;}
@media (max-width: 640px) {table.models th, table.models td {padding: .6rem .3rem; font-size: .9rem;}}
</style>"""
