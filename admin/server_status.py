"""서버 상태(GPU, 메모리, CPU, 디스크, AI 모델)를 읽어 관리자 화면에 보여 주는 파일

값을 가져오는 곳은 두 군데
- GPU, 디스크, AI 모델: monitoring/gpu_ollama_exporter.py가 내보내는 숫자 (METRICS_URL)
- CPU, 메모리: 리눅스의 /proc 파일. 컨테이너 안에서 읽어도 Ubuntu(WSL) 전체의 값이 나옴
"""
import os, re, time
from html import escape
import requests
import streamlit as st

METRICS_URL = os.environ.get("METRICS_URL", "http://localhost:9835/metrics")
GB = 1024 ** 3
BUSY = 90  # 이 %부터 "거의 가득 참"이라고 알림
LINE = re.compile(r'^(\w+)(?:\{model="(.*)"\})? (\S+)$')


def parse(text):
    """'이름{model="모델"} 숫자' 줄들을 {이름: {모델: 숫자}}로 바꿈. 모델이 없는 값은 모델 자리가 빈 글자"""
    out = {}
    for line in text.splitlines():
        found = LINE.match(line)
        if found:
            name, model, value = found.groups()
            try:
                out.setdefault(name, {})[model or ""] = float(value)
            except ValueError:
                pass
    return out


def read_exporter():
    """연결이 안 되거나 다른 내용이 오면 빈 것을 돌려줌. 관리자 화면의 나머지는 그대로 나옴"""
    try:
        r = requests.get(METRICS_URL, timeout=6)
        return parse(r.text) if r.status_code == 200 else {}
    except requests.RequestException:
        return {}


def read_memory(path="/proc/meminfo"):
    """(쓰는 양, 전체) 바이트. 쓰는 양은 전체에서 '더 쓸 수 있는 양'을 뺀 것"""
    try:
        with open(path) as f:
            kb = {line.split(":")[0]: int(line.split()[1]) for line in f}
        return (kb["MemTotal"] - kb["MemAvailable"]) * 1024, kb["MemTotal"] * 1024
    except (OSError, KeyError, ValueError, IndexError):
        return None, None


def cpu_ticks(path="/proc/stat"):
    """켜진 뒤로 CPU가 (쉰 시간, 전체 시간)"""
    try:
        with open(path) as f:
            t = [int(x) for x in f.readline().split()[1:9]]
        return t[3] + t[4], sum(t)
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent(before, after):
    """두 시점 사이에 CPU가 일한 비율(%)"""
    if not before or not after or after[1] <= before[1]:
        return None
    return min(100, max(0, 100 * (1 - (after[0] - before[0]) / (after[1] - before[1]))))


def meter(title, percent, detail="", busy=True):
    """이름, 큰 숫자, 막대 한 칸. 값을 못 읽으면 0으로 꾸미지 않고 '값 없음'으로 적음"""
    if percent is None:
        return f'<div class="meter"><h4>{title}</h4><b class="none">값 없음</b><p>{detail}</p></div>'
    full = busy and percent >= BUSY
    return (f'<div class="meter{" full" if full else ""}"><h4>{title}</h4><b>{percent:.0f}%</b>'
            f'<div class="bar"><i style="width:{min(percent, 100):.1f}%"></i></div>'
            f'<p>{detail}{" · 거의 가득 참" if full else ""}</p></div>')


def number(title, value, unit, detail=""):
    if value is None:
        return f'<div class="meter"><h4>{title}</h4><b class="none">값 없음</b><p>{detail}</p></div>'
    return f'<div class="meter"><h4>{title}</h4><b>{value:.0f}{unit}</b><p>{detail}</p></div>'


def used(title, amount, total):
    if amount is None or not total:
        return meter(title, None)
    return meter(title, 100 * amount / total, f"{amount / GB:.1f}GB / {total / GB:.1f}GB")


def grid(*items):
    return f'<div class="meters">{"".join(items)}</div>'


def model_rows(m):
    """필요한 모델과 지금 올라가 있는 모델을 한 줄씩. 모델 이름은 escape로 바꿔 넣음"""
    installed, size = m.get("pc_ollama_model_installed", {}), m.get("pc_ollama_model_size_bytes", {})
    on_gpu = m.get("pc_ollama_model_gpu_bytes", {})
    rows = ""
    for name in sorted({*installed, *size}):
        if size.get(name):
            part = 100 * on_gpu.get(name, 0) / size[name]
            state = "GPU에서 실행 중" if part >= 99.5 else f"GPU {part:.0f}%, 나머지는 CPU (느려질 수 있음)"
            memory = f"{size[name] / GB:.1f}GB"
        else:
            state, memory = ("설치 안 됨" if installed.get(name) == 0 else "쉬는 중 (쓰면 다시 올라감)"), "-"
        rows += f'<tr><td class="name">{escape(name)}</td><td>{state}</td><td class="num">{memory}</td></tr>'
    return (f'<table class="models"><thead><tr><th>AI 모델</th><th>상태</th><th class="num">쓰는 메모리</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>') if rows else ""


@st.fragment(run_every=10)
def show():
    """10초마다 이 부분만 새로 읽음"""
    now = cpu_ticks()
    before = st.session_state.get("cpu_ticks")
    if now and not before:  # CPU 사용률은 두 번 재야 알 수 있어 처음에만 잠깐 기다림
        before = now
        time.sleep(0.3)
        now = cpu_ticks()
    st.session_state.cpu_ticks = now
    m = read_exporter()

    def one(name):
        return m.get(name, {}).get("")

    st.subheader("GPU")
    if not one("pc_gpu_up"):
        st.warning("GPU 정보를 읽는 프로그램(gpu-ollama-exporter)이 응답하지 않습니다." if not m else
                   "GPU를 읽지 못했습니다. NVIDIA 드라이버를 확인하세요.")
    else:
        usage, heat = one("pc_gpu_utilization_ratio"), one("pc_gpu_thermal_slowdown")
        st.html(grid(meter("GPU 사용률", None if usage is None else usage * 100, busy=False),
                     used("GPU 메모리", one("pc_gpu_memory_used_bytes"), one("pc_gpu_memory_total_bytes")),
                     number("GPU 온도", one("pc_gpu_temperature_celsius"), "°C",
                            "" if heat is None else "뜨거워서 느려지는 중" if heat else "열로 느려지지 않음"),
                     number("GPU 전력", one("pc_gpu_power_watts"), "W")))
    st.subheader("컴퓨터")
    free, total = one("pc_windows_disk_free_bytes"), one("pc_windows_disk_total_bytes")
    st.html(grid(meter("CPU", cpu_percent(before, now), busy=False), used("메모리", *read_memory()),
                 used("C 드라이브", None if free is None or total is None else total - free, total)))
    st.caption("CPU와 메모리는 Ubuntu(WSL)의 값이라 Windows 작업 관리자의 숫자와 다릅니다.")
    if "pc_ollama_up" in m:
        st.subheader("AI 모델")
        if one("pc_ollama_up"):
            st.html(model_rows(m))
        else:
            st.error("Ollama가 응답하지 않습니다.")
    st.caption(f"{time.strftime('%H:%M:%S', time.gmtime(time.time() + 9 * 3600))}에 읽음. 10초마다 새로 읽습니다.")
