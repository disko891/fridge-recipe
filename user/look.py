"""화면 모양을 정하는 파일. 색, 글꼴, 요리 한 개를 그리는 틀이 모두 여기에 있음"""
from html import escape
from photos import LICENSE, PHOTOS


def e(text):
    # 레시피에는 다른 사람이 제안한 글도 있으므로, 글이 HTML 코드로 실행되지 않게 바꿈
    return escape(str(text))


def photo(name):
    """요리 사진과 출처. 사진이 없으면 빈 글자를 돌려줌"""
    if name not in PHOTOS:
        return ""
    file, author, url = PHOTOS[name]
    return (f'<figure><img src="app/static/photos/{file}" alt="{e(name)} 참고 사진"><figcaption>참고 사진: '
            f'<a href="{url}" target="_blank">{e(author)}</a>, <a href="{LICENSE}" target="_blank">CC BY 2.0</a>, 크기 조정</figcaption></figure>')


def time_text(recipe):
    # 자료에 시간이 없는 레시피는 지어내지 않고 정보 없음으로 보여 줌
    return f"{recipe['minutes']}분" if recipe.get("minutes") else "시간 정보 없음"


def foods(recipe):
    text = ""
    if recipe["have"]:
        text += f"<dt>있어요</dt><dd>{e(', '.join(recipe['have']))}</dd>"
    if recipe["missing"]:
        text += f'<dt>더 필요해요</dt><dd class="need">{e(", ".join(recipe["missing"]))}</dd>'
    if recipe["seasonings"]:
        text += f"<dt>양념</dt><dd>{e(', '.join(recipe['seasonings']))}</dd>"
    return f"<dl>{text}</dl>"


def steps(recipe):
    return "<ol>" + "".join(f"<li>{e(s)}</li>" for s in recipe["steps"]) + "</ol>"


def source(recipe):
    return f'<p class="src">출처: {e(recipe.get("source", "출처 미기록"))}</p>'


def big(recipe):
    """가장 잘 맞는 요리. 사진이 없으면 사진 자리를 비워 두지 않고 요리 이름부터 바로 보여 줌"""
    pic = photo(recipe["name"])
    return (f'<article class="best{"" if pic else " nopic"}">{pic}<div class="text"><h2>{e(recipe["name"])}</h2>'
            f'<p class="why"><b>{time_text(recipe)}</b> {e(recipe["reason"])}</p>'
            f'<div class="two">{foods(recipe)}{steps(recipe)}</div>{source(recipe)}</div></article>')


def small(recipe):
    # 사진이 없는 요리는 연한 바탕을 깔고 만드는 법을 펼쳐서, 옆 요리의 사진 높이만큼 글로 채움
    pic = photo(recipe["name"])
    return (f'<article class="other{"" if pic else " nopic"}">{pic}<h3>{e(recipe["name"])}</h3><p class="why"><b>{time_text(recipe)}</b> {e(recipe["reason"])}</p>'
            f'{foods(recipe)}<details{"" if pic else " open"}><summary>만드는 법</summary>{steps(recipe)}{source(recipe)}</details></article>')


def ai_card(recipe):
    return (f'<article class="fromai"><h3>{e(recipe["name"])}</h3><p class="why">{e(recipe["desc"])} AI가 예상한 시간은 {time_text(recipe)}입니다.</p>'
            f'<div class="two">{foods(recipe)}{steps(recipe)}</div>{source(recipe)}</article>')


def note():
    """추천받기 전에 오른쪽에 보이는 사진"""
    return f'<div class="hero">{photo("비빔밥")}</div>'


CSS = """<style>
.stApp {word-break: keep-all;}
.stMainBlockContainer {padding: 0; max-width: none;}
.stMainBlockContainer > div > [data-testid="stVerticalBlock"], .stMainBlockContainer [data-testid="stVerticalBlock"] {gap: 1rem;}
.stApp header {display: none;}
[data-testid="stCaptionContainer"] {opacity: 1;}
[data-testid="stCaptionContainer"] p {color: #5A544B; font-size: .9rem;}
h1, h2, h3, h4, p, li, dd {word-break: keep-all !important;}
/* 맨 위 메뉴 */
.st-key-topbar {padding: .9rem 3rem; gap: 1.6rem !important; background: #1F5C3A;}
.st-key-topbar > div:first-child {margin-right: auto;}
.brand {font-weight: 900; font-size: 1.15rem; color: #fff; white-space: nowrap;}
.st-key-topbar button {border: 0; background: none; padding: 0; min-height: 2.5rem; color: #fff;}
.st-key-topbar button:hover {text-decoration: underline; text-underline-offset: .3em; color: #fff; background: none;}
.stMainBlockContainer .stHorizontalBlock:has(.st-key-ask_panel) {margin-top: -1rem;}
@media (min-width: 641px) {.st-key-ask_panel {position: sticky; top: 0;}}
/* 입력 */
.st-key-ask_panel {padding: 3.2rem 3rem;}
.st-key-ask_panel h1 {font-size: clamp(2.6rem, 4.6vw, 4.4rem); line-height: 1.08; letter-spacing: -.045em; padding: 0 0 .6rem;}
.st-key-ask_panel label p {font-weight: 700; font-size: 1rem;}
[data-testid="stTextAreaRootElement"] {border-width: 0 0 2px !important; background: none;}
.stTextArea textarea {font-size: 1.35rem; line-height: 1.5; padding: .4rem 0; background: none;}
.stFormSubmitButton button {min-height: 3.6rem;}
.stFormSubmitButton button p {font-weight: 700; font-size: 1.15rem;}
/* 사진과 결과 */
.st-key-result_panel [data-testid="stCaptionContainer"] {padding: 1rem 3rem 0;}
.st-key-result_panel [data-testid="stAlert"] {margin: 2rem 3rem;}
figure {margin: 0; position: relative;}
figure img {display: block; width: 100%; object-fit: cover;}
figcaption {font-size: .8rem; color: #5A544B; padding: .35rem 0;}
figcaption a {color: inherit;}
.hero img {height: calc(100vh - 6.2rem); min-height: 640px; max-height: 940px;}
.hero figcaption, .best figcaption {padding-left: 3rem;}
.best img {height: 62vh; min-height: 420px; max-height: 640px; object-position: 50% 30%;}
.best .text {padding: .6rem 3rem 2.5rem;}
.best h2 {font-size: clamp(2.6rem, 5vw, 4.6rem); font-weight: 900; letter-spacing: -.05em; line-height: 1.05; margin: 0; padding: 0;}
.why {font-size: 1.1rem; margin: .8rem 0 1.4rem;}
.why b {color: #1F5C3A; font-weight: 900; margin-right: .5rem;}
.two {display: grid; grid-template-columns: 2fr 3fr; gap: 2.5rem;}
dl, dt, dd, dl > * {margin-left: 0 !important; padding-left: 0 !important;}
dl {margin: 0;} dt {font-weight: 700; margin: 0;} dd {margin: 0 0 .8rem;} .need {color: #C2331B; font-weight: 700;}
ol {margin: 0; padding-left: 1.4rem;} li {margin: 0 0 .6rem; padding-left: .3rem; font-size: 1.08rem;} li::marker {font-weight: 900; color: #1F5C3A;}
.src {color: #5A544B; font-size: .85rem; margin: 1.2rem 0 0;}
/* 사진이 없는 요리: 연한 바탕을 깔고 글자를 키워서 왼쪽 입력 칸 높이만큼 채움 */
.best.nopic {background: #E6EDE2;} .best.nopic .text {padding-top: 3.2rem;}
@media (min-width: 641px) {
  .best.nopic {min-height: 800px;} .best.nopic h2 {font-size: clamp(3rem, 6.4vw, 6rem);}
  .best.nopic .why {font-size: 1.3rem; margin: 1.4rem 0 2.6rem;} .best.nopic dl {font-size: 1.25rem;} .best.nopic dd {margin-bottom: 1.4rem;}
  .best.nopic li {font-size: 1.4rem; margin-bottom: 1.3rem;}
}
.st-key-others {padding: 2rem 3rem;}
.st-key-others h3, .st-key-ai h3 {font-size: 1.9rem; letter-spacing: -.03em;}
.row {display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 2.5rem;}
.other img {height: 340px;}
.other.nopic {background: #E6EDE2; padding: 1.6rem;}
.other h3 {font-size: 1.6rem !important; font-weight: 900; margin: .3rem 0 0; padding: 0;}
.other .why {font-size: 1rem; margin: .4rem 0 1rem;}
summary {cursor: pointer; font-weight: 700; padding: .7rem 0; border-top: 2px solid #16130F;}
.st-key-ai {padding: 3rem; background: #E6EDE2;}
.st-key-ai .stButton button {background: #16130F; color: #fff; border: 0; min-height: 3rem; padding: 0 1.6rem;}
.fromai h3 {margin: 0; padding: 0;}
@media (max-width: 640px) {
  .st-key-topbar {padding: .6rem 1.1rem; gap: .2rem 1.1rem !important;}
  .st-key-topbar > div:first-child {flex-basis: 100%;}
  .st-key-ask_panel, .st-key-others, .st-key-ai {padding: 1.8rem 1.1rem;}
  .best .text {padding: .4rem 1.1rem 1.5rem;} .best.nopic .text {padding-top: 1.4rem;} .hero figcaption, .best figcaption {padding-left: 1.1rem;}
  .st-key-result_panel [data-testid="stCaptionContainer"] {padding: 0 1.1rem;}
  .hero img, .best img {height: 320px; min-height: 0;}
  .two {grid-template-columns: 1fr; gap: .6rem;}
}
</style>"""
