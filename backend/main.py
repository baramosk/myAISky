"""
myAISky - AI Weather & Agent Monitoring Dashboard (백엔드 진입점)

실행 (프로젝트 루트에서):
    run.bat   (Windows)
    또는
    uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000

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
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import database

# ---------------------------------------------------------------------------
# 경로 & 기본 설정
# ---------------------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parent        # backend/
PROJECT_DIR = BACKEND_DIR.parent                     # 프로젝트 루트
FRONTEND_DIR = PROJECT_DIR / "frontend"              # 대시보드 HTML/CSS/이미지
INDEX_HTML = FRONTEND_DIR / "index.html"
IMAGE_DIR = FRONTEND_DIR / "images"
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
# 인메모리 상태 (온도 트렌드 차트/에이전트 로그용 - 서버 재시작 시 초기화)
# 영구 보관이 필요한 기상 기록은 SQLite(weather_logs)에 적재됩니다.
# ---------------------------------------------------------------------------
_state_lock = threading.Lock()
_cache: dict = {"data": None, "at": 0.0}
_history: deque = deque(maxlen=48)   # 온도 트렌드 기록
_logs: deque = deque(maxlen=200)     # AI 에이전트 로그


class ReportRequest(BaseModel):
    title: str = "일일 기상 리포트"


class WeatherRecordIn(BaseModel):
    """외부에서 기상 기록을 직접 적재할 때 사용하는 요청 본문."""
    temperature: float = Field(..., ge=-100, le=100, description="기온(°C)")
    condition: str = Field(..., min_length=1, max_length=50, description="날씨 상태 문구")
    timestamp: Optional[str] = Field(
        None, max_length=32, description="관측 시각 (YYYY-MM-DD HH:MM[:SS]). 생략 시 현재 시각(KST)"
    )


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


def _persist_observation(data: dict) -> None:
    """관측 결과를 SQLite에 적재. 실패해도 대시보드 응답은 계속 동작하도록 예외는 로그로만 남깁니다."""
    try:
        database.insert_weather_log(
            temperature=data["temperature"],
            condition=data["status"],
            timestamp=data["fetched_at"],
        )
    except Exception as exc:  # DB 오류가 기상 조회 자체를 막지 않도록 격리
        add_log("WARN", f"DB 적재 실패: {exc}")


def get_weather(force: bool = False) -> dict:
    """캐시를 활용해 현재 기상 데이터를 반환하고, 온도 트렌드 기록을 갱신합니다.
    새로 수집한 관측값만 DB에 적재합니다 (캐시 hit 시에는 중복 적재하지 않음)."""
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

    _persist_observation(data)

    with _state_lock:
        _cache["data"] = data
        _cache["at"] = time.time()
        _history.append({"time": datetime.now(KST).strftime("%H:%M"), "temperature": data["temperature"]})
        history = list(_history)

    return {**data, "history": history}


# ---------------------------------------------------------------------------
# FastAPI 앱
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    """서버 시작 시 SQLite DB 파일/테이블을 자동 생성합니다."""
    database.init_db()
    add_log("INFO", f"SQLite 준비 완료 · {database.DB_PATH.name}")
    add_log("INFO", "myAISky 백엔드 시작 · 에이전트 대기 중")
    yield


app = FastAPI(title="myAISky", version="0.2.0", lifespan=lifespan)

# frontend/images/ 를 /images 경로로 공개 → 배경 이미지(/images/sky.jpg) 로드
app.mount("/images", StaticFiles(directory=IMAGE_DIR), name="images")


@app.get("/")
def index() -> FileResponse:
    """대시보드 HTML (frontend/index.html)."""
    return FileResponse(INDEX_HTML, media_type="text/html; charset=utf-8")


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
# SQLite 기상 기록 API (weather_logs 테이블)
# ---------------------------------------------------------------------------
@app.get("/api/records")
def api_records(
    limit: int = Query(50, ge=1, le=200, description="조회 건수 (1~200)"),
    offset: int = Query(0, ge=0, description="건너뛸 건수"),
) -> dict:
    """저장된 기상 기록을 최신순으로 조회합니다."""
    return {
        "total": database.count_weather_logs(),
        "limit": limit,
        "offset": offset,
        "items": database.fetch_weather_logs(limit=limit, offset=offset),
    }


@app.post("/api/records", status_code=201)
def api_create_record(req: WeatherRecordIn) -> dict:
    """외부 소스의 기상 기록을 직접 적재합니다 (id, temperature, condition, timestamp)."""
    timestamp = req.timestamp or datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    try:
        new_id = database.insert_weather_log(req.temperature, req.condition, timestamp)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DB 적재 실패: {exc}")
    add_log("OK", f"기상 기록 적재 · id={new_id} · {req.temperature}°C · {req.condition}")
    return {"id": new_id, "temperature": req.temperature, "condition": req.condition, "timestamp": timestamp}
