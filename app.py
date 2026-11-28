"""
myAISky - AI Weather & Agent Monitoring Dashboard (1교시 백엔드)

실행 (프로젝트 루트에서):
    uvicorn app:app --reload --host 127.0.0.1 --port 8000

환경 변수:
    KMA_SERVICE_KEY : 공공데이터포털(data.go.kr)에서 발급받은 기상청 API 인증키(일반 인증키 Decoding).
                      설정하지 않으면 데모 데이터로 동작합니다.
"""

import math
import os
import random
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# 기본 설정
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
IMAGE_DIR = BASE_DIR / "images"
KST = timezone(timedelta(hours=9))

# 기상청 단기예보 API 중 '초단기실황조회' (공공데이터포털)
KMA_URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst"
KMA_SERVICE_KEY = os.getenv("KMA_SERVICE_KEY", "")

# 기본 관측 지점: 서울 시청
LOCATION_NAME = "서울특별시"
LAT, LON = 37.5665, 126.9780

CACHE_TTL_SECONDS = 300  # 기상 데이터 캐시 유지 시간 (5분)
PTY_LABELS = {  # 강수형태(PTY) 코드 → 상태 문구
    0: "강수 없음",
    1: "비",
    2: "비/눈",
    3: "눈",
    5: "빗방울",
    6: "빗방울·눈날림",
    7: "눈날림",
}

# ---------------------------------------------------------------------------
# 인메모리 상태 (샌드박스용 - 서버 재시작 시 초기화)
# ---------------------------------------------------------------------------
_state_lock = threading.Lock()
_cache: dict = {"data": None, "at": 0.0}
_history: deque = deque(maxlen=48)   # 온도 트렌드 기록
_logs: deque = deque(maxlen=200)     # AI 에이전트 로그


class ReportRequest(BaseModel):
    title: str = "일일 기상 리포트"


def add_log(level: str, message: str) -> None:
    """에이전트 로그 한 줄 추가. level: INFO / OK / WARN / AGENT"""
    entry = {
        "time": datetime.now(KST).strftime("%H:%M:%S"),
        "level": level,
        "message": message,
    }
    with _state_lock:
        _logs.append(entry)


# ---------------------------------------------------------------------------
# 기상청 좌표 변환 (위·경도 → 격자 nx, ny) - 기상청 공식 Lambert 변환식
# ---------------------------------------------------------------------------
def latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    RE, GRID = 6371.00877, 5.0           # 지구 반경(km), 격자 간격(km)
    SLAT1, SLAT2 = 30.0, 60.0            # 투영 위도
    OLON, OLAT = 126.0, 38.0             # 기준점 경도/위도
    XO, YO = 43, 136                     # 기준점 격자 좌표

    deg = math.pi / 180.0
    re = RE / GRID
    slat1, slat2 = SLAT1 * deg, SLAT2 * deg
    olon, olat = OLON * deg, OLAT * deg

    sn = math.tan(math.pi * 0.25 + slat2 * 0.5) / math.tan(math.pi * 0.25 + slat1 * 0.5)
    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1 * 0.5)
    sf = math.pow(sf, sn) * math.cos(slat1) / sn
    ro = math.tan(math.pi * 0.25 + olat * 0.5)
    ro = re * sf / math.pow(ro, sn)

    ra = math.tan(math.pi * 0.25 + lat * deg * 0.5)
    ra = re * sf / math.pow(ra, sn)
    theta = lon * deg - olon
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn

    nx = int(ra * math.sin(theta) + XO + 0.5)
    ny = int(ro - ra * math.cos(theta) + YO + 0.5)
    return nx, ny


def _ultra_srt_base(now: datetime) -> tuple[str, str]:
    """초단기실황의 base_date / base_time 계산.
    정시 관측값은 매시 40분 이후 조회 가능하므로 40분을 뺀 시각의 정시를 사용합니다."""
    t = now - timedelta(minutes=40)
    return t.strftime("%Y%m%d"), t.strftime("%H") + "00"


# ---------------------------------------------------------------------------
# 기상 데이터 수집
# ---------------------------------------------------------------------------
def fetch_kma_observation(lat: float, lon: float) -> dict:
    """기상청 초단기실황 API 호출 → 기온(T1H), 습도(REH), 풍속(WSD), 강수형태(PTY) 반환."""
    nx, ny = latlon_to_grid(lat, lon)
    base_date, base_time = _ultra_srt_base(datetime.now(KST))

    params = {
        "serviceKey": KMA_SERVICE_KEY,
        "pageNo": 1,
        "numOfRows": 10,
        "dataType": "JSON",
        "base_date": base_date,
        "base_time": base_time,
        "nx": nx,
        "ny": ny,
    }
    resp = requests.get(KMA_URL, params=params, timeout=5)
    resp.raise_for_status()
    body = resp.json()["response"]

    if body["header"]["resultCode"] != "00":
        raise RuntimeError(f"기상청 응답 오류: {body['header']['resultMsg']}")

    items = body["body"]["items"]["item"]
    values = {item["category"]: item["obsrValue"] for item in items}

    return {
        "temperature": float(values["T1H"]),
        "humidity": float(values["REH"]),
        "wind_speed": float(values["WSD"]),
        "precipitation_code": int(float(values.get("PTY", 0))),
        "observed_at": f"{base_date[:4]}-{base_date[4:6]}-{base_date[6:]} {base_time[:2]}:00",
    }


def demo_observation() -> dict:
    """API 키가 없거나 호출 실패 시 사용하는 데모 데이터 (하루 주기 온도 곡선 + 약간의 노이즈)."""
    now = datetime.now(KST)
    temp = 18 + 6 * math.sin((now.hour - 9) / 24 * 2 * math.pi) + random.uniform(-0.5, 0.5)
    return {
        "temperature": round(temp, 1),
        "humidity": round(random.uniform(45, 70)),
        "wind_speed": round(random.uniform(0.5, 4.5), 1),
        "precipitation_code": 0,
        "observed_at": now.strftime("%Y-%m-%d %H:%M"),
    }


def get_weather(force: bool = False) -> dict:
    """캐시를 활용해 현재 기상 데이터를 반환하고, 온도 트렌드 기록을 갱신합니다."""
    with _state_lock:
        cached = _cache["data"]
        if not force and cached and time.time() - _cache["at"] < CACHE_TTL_SECONDS:
            return {**cached, "history": list(_history)}

    source, error = "demo", None
    if KMA_SERVICE_KEY:
        try:
            obs = fetch_kma_observation(LAT, LON)
            source = "KMA"
        except Exception as exc:  # 네트워크/인증/파싱 오류 → 데모로 대체
            error = str(exc)
            obs = demo_observation()
            add_log("WARN", f"기상청 호출 실패, 데모 데이터로 대체: {exc}")
    else:
        obs = demo_observation()

    data = {
        "location": LOCATION_NAME,
        "source": source,
        "temperature": obs["temperature"],
        "humidity": obs["humidity"],
        "wind_speed": obs["wind_speed"],
        "precipitation_code": obs["precipitation_code"],
        "status": PTY_LABELS.get(obs["precipitation_code"], "알 수 없음"),
        "observed_at": obs["observed_at"],
        "fetched_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S"),
        "error": error,
    }

    with _state_lock:
        _cache["data"] = data
        _cache["at"] = time.time()
        _history.append({"time": datetime.now(KST).strftime("%H:%M"), "temperature": data["temperature"]})
        history = list(_history)

    return {**data, "history": history}


# ---------------------------------------------------------------------------
# FastAPI 앱
# ---------------------------------------------------------------------------
app = FastAPI(title="myAISky", version="0.1.0")

# images/ 폴더를 /images 경로로 공개 → 배경 이미지(/images/sky.jpg) 로드
app.mount("/images", StaticFiles(directory=IMAGE_DIR), name="images")

add_log("INFO", "myAISky 백엔드 시작 · 에이전트 대기 중")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return HTML_PAGE


@app.get("/api/weather")
def api_weather() -> dict:
    """현재 기상 데이터 (JSON)."""
    return get_weather()


@app.post("/api/sync")
def api_sync() -> dict:
    """[Manual Control] 기상 데이터 강제 동기화."""
    add_log("AGENT", "수동 동기화 요청 수신 → 기상 데이터 갱신 시작")
    data = get_weather(force=True)
    add_log("OK", f"동기화 완료 · {data['temperature']}°C · {data['status']} ({data['source']})")
    return {"ok": True, "weather": data}


@app.get("/api/logs")
def api_logs(limit: int = 50) -> list:
    """AI 에이전트 로그 (최근 limit 건)."""
    with _state_lock:
        return list(_logs)[-max(1, min(limit, 200)):]


@app.post("/api/report")
def api_report(req: ReportRequest) -> dict:
    """[Manual Control] 현재 상태와 온도 트렌드를 요약한 텍스트 리포트 생성."""
    data = get_weather()
    temps = [h["temperature"] for h in data["history"]]
    lines = [
        f"[{req.title}]",
        f"- 지역: {data['location']} (데이터 출처: {data['source']})",
        f"- 관측 시각: {data['observed_at']}",
        f"- 현재 기온: {data['temperature']}°C",
        f"- 습도: {data['humidity']}%",
        f"- 풍속: {data['wind_speed']} m/s",
        f"- 상태: {data['status']}",
    ]
    if temps:
        lines.append(
            f"- 온도 트렌드({len(temps)}건): 최저 {min(temps):.1f}°C / "
            f"최고 {max(temps):.1f}°C / 평균 {sum(temps) / len(temps):.1f}°C"
        )
    report = "\n".join(lines)
    add_log("AGENT", f"리포트 생성 완료 · '{req.title}'")
    return {"title": req.title, "generated_at": data["fetched_at"], "report": report}


# ---------------------------------------------------------------------------
# 대시보드 HTML (배경: /images/sky.jpg)
# ---------------------------------------------------------------------------
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>myAISky · AI Weather Dashboard</title>
<style>
  :root {
    --cream: #F8F5EE;
    --card: #FFFDF8;
    --ink: #2B2A27;
    --muted: #7B776D;
    --accent: #C8875A;
    --charcoal: #1F2326;
    --line: rgba(43, 42, 39, 0.12);
    --ok: #3C6E47;
  }

  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    min-height: 100vh;
    padding: 24px 16px;
    font-family: "Pretendard", "Noto Sans KR", "Malgun Gothic", system-ui, sans-serif;
    color: var(--ink);
    background-color: #6E8AA6;
    background-image: url('/images/sky.jpg');
    background-size: cover;
    background-position: center;
    background-repeat: no-repeat;
    background-attachment: fixed;
  }

  .container {
    max-width: 1200px;
    margin: 0 auto;
    padding: 28px 28px 32px;
    background: rgba(248, 245, 238, 0.94);
    border-radius: 28px;
    box-shadow: 0 20px 50px rgba(20, 30, 50, 0.28);
    backdrop-filter: blur(6px);
  }

  /* 헤더 */
  header {
    display: flex; flex-wrap: wrap; align-items: center;
    justify-content: space-between; gap: 12px;
    margin-bottom: 22px;
  }
  h1 { margin: 0; font-size: 2rem; letter-spacing: -0.02em; }
  .subtitle { margin: 4px 0 0; color: var(--muted); font-size: 0.95rem; }
  .badge {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 7px 14px; border-radius: 999px;
    background: #E4EEE0; color: var(--ok); font-size: 0.85rem; font-weight: 600;
  }
  .dot {
    width: 9px; height: 9px; border-radius: 50%; background: #4CAF50;
    box-shadow: 0 0 0 0 rgba(76, 175, 80, 0.6);
    animation: pulse 2s infinite;
  }
  @keyframes pulse {
    0% { box-shadow: 0 0 0 0 rgba(76, 175, 80, 0.6); }
    70% { box-shadow: 0 0 0 10px rgba(76, 175, 80, 0); }
    100% { box-shadow: 0 0 0 0 rgba(76, 175, 80, 0); }
  }

  /* 상단 통계 카드 */
  .stats {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px;
    margin-bottom: 18px;
  }
  .card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 18px;
    padding: 18px 20px;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.06);
  }
  .stat-label { font-size: 0.82rem; color: var(--muted); margin-bottom: 6px; }
  .stat-value { font-size: 1.7rem; font-weight: 700; letter-spacing: -0.02em; }

  /* 2분할 메인 */
  .main {
    display: grid; grid-template-columns: 1.2fr 1fr; gap: 18px;
    margin-bottom: 18px;
  }
  .card h2 { margin: 0 0 4px; font-size: 1.05rem; }
  .card .hint { margin: 0 0 14px; font-size: 0.82rem; color: var(--muted); }
  .meta { font-size: 0.88rem; color: var(--muted); margin-bottom: 10px; }
  .pill {
    display: inline-block; padding: 4px 12px; border-radius: 999px;
    background: #F3E6D8; color: #8A5630; font-size: 0.85rem; font-weight: 600;
  }
  #trend { width: 100%; height: auto; display: block; margin-top: 8px; }
  .err { color: #B05A3C; font-size: 0.85rem; min-height: 1.2em; margin-top: 8px; }

  /* AI 에이전트 로그 (다크 차콜) */
  .agent {
    background: var(--charcoal);
    color: #E6E3DC;
    border: none;
  }
  .agent h2 { color: #F4F1EA; }
  .agent .hint { color: #8C9298; }
  #logs {
    height: 300px; overflow-y: auto; padding: 12px 14px;
    background: #15181A; border-radius: 12px;
    font-family: Consolas, "D2Coding", ui-monospace, monospace; font-size: 0.8rem;
  }
  .log-row { display: flex; gap: 8px; padding: 3px 0; line-height: 1.5; align-items: baseline; }
  .log-time { color: #6F767D; flex: 0 0 62px; }
  .log-level {
    flex: 0 0 52px; text-align: center; border-radius: 4px; padding: 0 4px;
    font-size: 0.72rem; font-weight: 700;
  }
  .lv-info  { color: #9EC5E8; background: rgba(158, 197, 232, 0.12); }
  .lv-ok    { color: #A6D8A8; background: rgba(166, 216, 168, 0.12); }
  .lv-warn  { color: #F2C07B; background: rgba(242, 192, 123, 0.12); }
  .lv-agent { color: #D7B3F0; background: rgba(215, 179, 240, 0.12); }
  .log-msg { flex: 1; word-break: break-word; }

  /* 수동 제어 패널 */
  .control { margin-bottom: 0; }
  .control-actions { display: flex; flex-wrap: wrap; gap: 10px; }
  button {
    font: inherit; font-weight: 600; cursor: pointer;
    padding: 11px 20px; border-radius: 12px; border: 1px solid transparent;
    transition: transform 0.1s, opacity 0.2s;
  }
  button:active { transform: scale(0.98); }
  button:disabled { opacity: 0.5; cursor: wait; }
  .btn-primary { background: var(--accent); color: #fff; }
  .btn-secondary { background: transparent; color: var(--ink); border-color: var(--line); }
  #report {
    margin: 14px 0 0; padding: 14px; white-space: pre-wrap;
    background: #F2EEE6; border-radius: 12px; font-size: 0.88rem; line-height: 1.6;
    min-height: 0;
  }
  #report:empty { display: none; }

  footer { margin-top: 20px; text-align: center; font-size: 0.78rem; color: var(--muted); }

  /* 반응형 */
  @media (max-width: 860px) {
    .main { grid-template-columns: 1fr; }
  }
  @media (max-width: 600px) {
    body { padding: 12px 10px; }
    .container { padding: 20px 16px 24px; border-radius: 22px; }
    h1 { font-size: 1.6rem; }
    .stats { grid-template-columns: repeat(2, 1fr); gap: 10px; }
    .stat-value { font-size: 1.35rem; }
    .control-actions button { flex: 1 1 100%; }
  }
</style>
</head>
<body>
<div class="container">

  <header>
    <div>
      <h1>myAISky</h1>
      <p class="subtitle">AI Weather &amp; Agent Monitoring Dashboard</p>
    </div>
    <span class="badge"><span class="dot"></span>24/7 Sandbox Active</span>
  </header>

  <section class="stats">
    <div class="card">
      <div class="stat-label">현재 기온</div>
      <div class="stat-value" id="stat-temp">--</div>
    </div>
    <div class="card">
      <div class="stat-label">습도</div>
      <div class="stat-value" id="stat-humidity">--</div>
    </div>
    <div class="card">
      <div class="stat-label">풍속</div>
      <div class="stat-value" id="stat-wind">--</div>
    </div>
    <div class="card">
      <div class="stat-label">강수 상태</div>
      <div class="stat-value" id="stat-status">--</div>
    </div>
  </section>

  <section class="main">
    <div class="card">
      <h2>실시간 기상 데이터 분석</h2>
      <p class="hint">관측 지점 기준 · 온도 트렌드</p>
      <div class="meta">
        <span id="detail-location">--</span> ·
        <span id="detail-observed">--</span>
      </div>
      <svg id="trend" viewBox="0 0 600 200" role="img" aria-label="온도 트렌드 차트">
        <text x="300" y="100" text-anchor="middle" fill="#7B776D">데이터 수집 중...</text>
      </svg>
      <div class="err" id="detail-error"></div>
    </div>

    <div class="card agent">
      <h2>AI 에이전트 실시간 로그</h2>
      <p class="hint">에이전트 동작 및 시스템 이벤트 (5초마다 갱신)</p>
      <div id="logs"></div>
    </div>
  </section>

  <section class="card control">
    <h2>Manual Control Panel</h2>
    <p class="hint">기상 데이터를 즉시 동기화하거나, 현재 상태 리포트를 생성합니다.</p>
    <div class="control-actions">
      <button class="btn-primary" id="btn-sync">데이터 동기화</button>
      <button class="btn-secondary" id="btn-report">리포트 생성</button>
    </div>
    <pre id="report"></pre>
  </section>

  <footer>myAISky · FastAPI Mini Backend</footer>
</div>

<script>
  const $ = (id) => document.getElementById(id);
  const PTY_NOTE = { "KMA": "기상청", "demo": "데모" };

  async function loadWeather() {
    try {
      const res = await fetch('/api/weather');
      const d = await res.json();
      $('stat-temp').textContent = d.temperature.toFixed(1) + '°C';
      $('stat-humidity').textContent = d.humidity + '%';
      $('stat-wind').textContent = d.wind_speed + ' m/s';
      $('stat-status').textContent = d.status;
      $('detail-location').textContent = d.location;
      $('detail-observed').textContent = d.observed_at + ' 관측 · 출처 ' + (PTY_NOTE[d.source] || d.source);
      $('detail-error').textContent = d.error ? '⚠ ' + d.error : '';
      drawChart(d.history);
    } catch (e) {
      $('detail-error').textContent = '서버 연결 실패: ' + e;
    }
  }

  function drawChart(points) {
    const svg = $('trend');
    const W = 600, H = 200, P = 28;
    if (!points || points.length < 2) {
      svg.innerHTML = '<text x="300" y="100" text-anchor="middle" fill="#7B776D">데이터 수집 중... (2건 이상 필요)</text>';
      return;
    }
    const vals = points.map(p => p.temperature);
    const min = Math.min(...vals) - 1, max = Math.max(...vals) + 1;
    const xs = i => P + i * (W - 2 * P) / (points.length - 1);
    const ys = v => H - P - (v - min) / (max - min) * (H - 2 * P);

    const line = points.map((p, i) => (i ? 'L' : 'M') + xs(i).toFixed(1) + ' ' + ys(p.temperature).toFixed(1)).join(' ');
    const area = line + ` L${xs(points.length - 1).toFixed(1)} ${H - P} L${xs(0).toFixed(1)} ${H - P} Z`;
    const last = points[points.length - 1];

    svg.innerHTML = `
      <defs>
        <linearGradient id="grad" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stop-color="#C8875A" stop-opacity="0.35"/>
          <stop offset="1" stop-color="#C8875A" stop-opacity="0"/>
        </linearGradient>
      </defs>
      <line x1="${P}" y1="${H - P}" x2="${W - P}" y2="${H - P}" stroke="rgba(43,42,39,0.15)"/>
      <path d="${area}" fill="url(#grad)"/>
      <path d="${line}" fill="none" stroke="#C8875A" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${xs(points.length - 1).toFixed(1)}" cy="${ys(last.temperature).toFixed(1)}" r="5" fill="#C8875A"/>
      <text x="${W - P}" y="${(ys(last.temperature) - 12).toFixed(1)}" text-anchor="end" font-size="13" font-weight="700" fill="#2B2A27">${last.temperature.toFixed(1)}°C</text>
      <text x="${P}" y="18" font-size="12" fill="#7B776D">최고 ${(Math.max(...vals)).toFixed(1)}°C</text>
      <text x="${P}" y="${H - 6}" font-size="12" fill="#7B776D">최저 ${(Math.min(...vals)).toFixed(1)}°C</text>
    `;
  }

  async function loadLogs() {
    try {
      const logs = await (await fetch('/api/logs?limit=60')).json();
      const box = $('logs');
      box.textContent = '';
      for (const l of logs) {
        const row = document.createElement('div');
        row.className = 'log-row';
        const t = document.createElement('span');
        t.className = 'log-time';
        t.textContent = l.time;
        const lv = document.createElement('span');
        lv.className = 'log-level lv-' + l.level.toLowerCase();
        lv.textContent = l.level;
        const m = document.createElement('span');
        m.className = 'log-msg';
        m.textContent = l.message;
        row.append(t, lv, m);
        box.append(row);
      }
      box.scrollTop = box.scrollHeight;
    } catch (e) { /* 연결 실패 시 다음 주기에 재시도 */ }
  }

  async function syncData() {
    const btn = $('btn-sync');
    btn.disabled = true;
    btn.textContent = '동기화 중...';
    try {
      await fetch('/api/sync', { method: 'POST' });
      await refreshAll();
    } catch (e) {
      $('detail-error').textContent = '동기화 실패: ' + e;
    } finally {
      btn.disabled = false;
      btn.textContent = '데이터 동기화';
    }
  }

  async function makeReport() {
    const btn = $('btn-report');
    btn.disabled = true;
    try {
      const res = await fetch('/api/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: '일일 기상 리포트' }),
      });
      const d = await res.json();
      $('report').textContent = d.report;
      loadLogs();
    } catch (e) {
      $('report').textContent = '리포트 생성 실패: ' + e;
    } finally {
      btn.disabled = false;
    }
  }

  function refreshAll() { return Promise.all([loadWeather(), loadLogs()]); }

  $('btn-sync').addEventListener('click', syncData);
  $('btn-report').addEventListener('click', makeReport);

  refreshAll();
  setInterval(loadWeather, 60000);
  setInterval(loadLogs, 5000);
</script>
</body>
</html>
"""
