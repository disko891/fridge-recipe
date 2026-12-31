"""서버 상태의 지난 기록을 시간별 그래프로 보여 주는 파일

기록은 PC1의 Prometheus가 모아 둔 것을 읽음 (PROMETHEUS_URL). 관리자 화면은 기록을 따로 저장하지 않으므로
화면을 닫거나 다시 켜도 기록은 그대로 남음
"""
import math, os, time
import altair as alt
import pandas as pd
import requests
import streamlit as st

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "").rstrip("/")
GREEN = "#1F5C3A"
# 기간: (전체 길이, 점 사이 간격) 초
RANGES = {"1시간": (3600, 60), "6시간": (6 * 3600, 180), "24시간": (24 * 3600, 600), "7일": (7 * 86400, 3600)}
# (이름, 단위, Prometheus에 묻는 식). WINDOW는 점 사이 간격으로 바뀌어, 점 하나가 그 시간의 평균이 됨
CHARTS = [
    ("GPU 사용률", "%", "100 * max(avg_over_time(pc_gpu_utilization_ratio[WINDOW]))"),
    ("GPU 메모리", "%", "100 * max(avg_over_time(pc_gpu_memory_used_bytes[WINDOW])) / max(avg_over_time(pc_gpu_memory_total_bytes[WINDOW]))"),
    ("GPU 온도", "°C", "max(avg_over_time(pc_gpu_temperature_celsius[WINDOW]))"),
    ("GPU 전력", "W", "max(avg_over_time(pc_gpu_power_watts[WINDOW]))"),
    # 쉰 시간을 전체 시간으로 나눔. 이렇게 해야 PC를 막 켠 때처럼 기록이 일부만 있어도 사용률이 부풀지 않음
    ("CPU", "%", '100 * (1 - sum(rate(node_cpu_seconds_total{job="node-exporter", mode=~"idle|iowait"}[RATE]))'
                 ' / sum(rate(node_cpu_seconds_total{job="node-exporter"}[RATE])))'),
    ("메모리", "%", '100 * (1 - sum(avg_over_time(node_memory_MemAvailable_bytes{job="node-exporter"}[WINDOW]))'
                  ' / sum(avg_over_time(node_memory_MemTotal_bytes{job="node-exporter"}[WINDOW])))'),
    ("C 드라이브", "%", "100 * (1 - max(avg_over_time(pc_windows_disk_free_bytes[WINDOW])) / max(avg_over_time(pc_windows_disk_total_bytes[WINDOW])))"),
]


def ask(query, start, end, step):
    """{시각: 값}을 돌려줌. 기록이 없으면 빈 것, Prometheus가 답하지 않으면 None"""
    # CPU 사용률은 두 번 이상 잰 값이 있어야 계산되므로 적어도 2분을 봄
    query = query.replace("WINDOW", f"{step}s").replace("RATE", f"{max(step, 120)}s")
    try:
        r = requests.get(f"{PROMETHEUS_URL}/api/v1/query_range", timeout=5,
                         params={"query": query, "start": start, "end": end, "step": step})
        if r.status_code != 200:
            return None
        found = r.json()["data"]["result"]
        points = found[0]["values"] if found else []
        return {int(t): float(v) for t, v in points if math.isfinite(float(v))}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def fill(points, start, end, step):
    """빠진 시각은 빈칸으로 둠. PC가 꺼져 있던 동안을 선으로 잇지 않게 함"""
    rows = pd.DataFrame({"시각": range(start, end + 1, step)})
    rows["값"] = [points.get(t) for t in rows["시각"]]
    rows["값"] = rows["값"].astype(float)
    # 앞뒤가 모두 빈칸이면 선이 그려지지 않으므로 점으로 보여 줌
    rows["혼자"] = rows["값"].notna() & rows["값"].shift().isna() & rows["값"].shift(-1).isna()
    rows["시각"] = pd.to_datetime(rows["시각"], unit="s", utc=True)
    return rows


def draw(rows, unit, span):
    top = {"domain": [0, 100]} if unit == "%" else {"zero": True, "nice": True}
    x = alt.X("시각:T", title=None, scale=alt.Scale(domain=[rows["시각"].iloc[0].isoformat(), rows["시각"].iloc[-1].isoformat()]),
              axis=alt.Axis(format="%m/%d" if span > 86400 else "%H:%M", grid=False, tickCount=5, labelColor="#5A544B", labelOverlap=True))
    y = alt.Y("값:Q", title=None, scale=alt.Scale(**top),
              axis=alt.Axis(tickCount=4, gridColor="#E4E1DB", domain=False, ticks=False, labelColor="#5A544B",
                            labelExpr=f"datum.label + '{unit}'"))
    base = alt.Chart(rows).encode(x=x, y=y)
    near = alt.selection_point(nearest=True, on="pointerover", encodings=["x"], empty=False)
    dots = base.mark_point(size=70, filled=True, color=GREEN).encode(
        opacity=alt.condition(near, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("시각:T", format="%m/%d %H:%M"), alt.Tooltip("값:Q", title=f"평균({unit})", format=".1f")],
    ).transform_filter("isValid(datum['값'])").add_params(near)
    alone = base.mark_point(size=40, filled=True, color=GREEN, opacity=1).transform_filter("datum['혼자']")
    line = base.mark_line(strokeWidth=2, color=GREEN)
    return (line + alone + dots).properties(height=170)


def every(step):
    return f"{step // 3600}시간" if step >= 3600 else f"{step // 60}분"


@st.fragment(run_every=60)
def show():
    """1분마다 이 부분만 새로 그림"""
    st.subheader("시간별 그래프")
    if not PROMETHEUS_URL:
        st.info("지난 기록을 모으는 Prometheus가 연결되지 않은 PC라 그래프가 없습니다. PC1에 배포하면 나옵니다.")
        return
    pick = st.segmented_control("볼 기간", list(RANGES), default="1시간", key="history_range") or "1시간"
    span, step = RANGES[pick]
    end = int(time.time()) // step * step
    start = end - span
    data = []
    for title, unit, query in CHARTS:
        points = ask(query, start, end, step)
        if points is None:  # 하나라도 답이 없으면 나머지를 묻느라 오래 기다리지 않게 멈춤
            st.warning("지난 기록을 모으는 Prometheus가 응답하지 않습니다.")
            return
        data.append((title, unit, points))
    if not any(points for _, _, points in data):
        st.info("이 기간에 쌓인 기록이 없습니다.")
        return
    for i in range(0, len(data), 2):
        for column, (title, unit, points) in zip(st.columns(2, gap="medium"), data[i:i + 2]):
            column.markdown(f"**{title}** ({unit})")
            if points:
                column.altair_chart(draw(fill(points, start, end, step), unit, span), width="stretch", key=f"history_{title}")
            else:
                column.caption("이 기간의 기록 없음")
    st.caption(f"점 하나는 {every(step)} 동안의 평균입니다. 선이 끊긴 곳은 PC가 꺼져 있었거나 값을 읽지 못한 때입니다.")
