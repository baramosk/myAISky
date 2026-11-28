# myAISky

AI Weather & Agent Monitoring Dashboard

실시간 기상 데이터를 받아와 감성적인 대시보드 UI로 보여주는 FastAPI 미니 백엔드입니다. 기상청 초단기실황 API를 연동하며, 키가 없으면 데모 데이터로 동작합니다. 수집한 기상 기록은 SQLite DB에 자동 적재됩니다.

## 주요 기능

- **대시보드 (`/`)**: 현재 기온, 습도, 풍속, 강수 상태 카드와 온도 트렌드 차트, AI 에이전트 로그 패널, 수동 제어 패널을 제공합니다.
- **기상 데이터 조회 (`/api/weather`)**: 현재 기상 데이터와 온도 기록을 JSON으로 반환합니다. 5분간 캐시하며, 새로 수집한 값만 DB에 적재합니다.
- **데이터 동기화 (`POST /api/sync`)**: 기상 데이터를 즉시 다시 가져옵니다.
- **에이전트 로그 (`/api/logs`)**: 최근 에이전트 및 시스템 이벤트를 반환합니다.
- **리포트 생성 (`POST /api/report`)**: 현재 상태와 온도 통계(최저/최고/평균)를 요약한 텍스트를 만듭니다.
- **기상 기록 적재·조회 (`/api/records`)**: SQLite(`weather_logs`) 테이블에 저장된 기록을 조회하고, 외부 데이터를 직접 적재합니다.

## 프로젝트 구조

```
myAISky/
├── backend/                  # 백엔드 (FastAPI + SQLite)
│   ├── __init__.py
│   ├── main.py               # 메인 실행 파일 (uvicorn 진입점: backend.main:app)
│   ├── database.py           # SQLite 연결, 테이블 생성, 적재/조회 함수
│   └── weather_logs.db       # 서버 최초 실행 시 자동 생성 (git 제외)
├── frontend/                 # 프런트엔드 (정적 리소스)
│   ├── index.html            # 대시보드 HTML/CSS/JS 템플릿 (백엔드가 `/`에서 렌더링)
│   └── images/
│       └── sky.jpg           # 배경 이미지 (`/images/sky.jpg`로 공개)
├── run.bat                   # Windows 서버 실행 스크립트
├── requirements.txt          # 의존성 목록
├── .env.example              # 환경 변수 예시
├── .gitignore
└── README.md
```

## 요구 사항

- Python 3.9 이상
- (선택) 공공데이터포털 기상청 API 인증키

## 설치 및 실행

### 1. 가상환경 생성 및 의존성 설치

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. (선택) 기상청 API 키 설정

공공데이터포털(data.go.kr)에서 **기상청 단기예보 조회서비스**의 '초단기실황조회' 활용을 신청하고, 발급된 **일반 인증키(Decoding)** 를 환경 변수로 설정합니다.

Windows (PowerShell):

```powershell
$env:KMA_SERVICE_KEY="발급받은_Decoding_인증키"
```

macOS / Linux:

```bash
export KMA_SERVICE_KEY="발급받은_Decoding_인증키"
```

> 키를 설정하지 않으면 데모 데이터로 동작합니다. 키가 있어도 호출이 실패하면 자동으로 데모 데이터로 대체되고, 에이전트 로그에 경고가 남습니다.
> Encoding 키를 넣으면 이중 인코딩되어 호출이 실패하니 Decoding 키를 사용하세요.

### 3. 서버 실행

**Windows (권장)**: 프로젝트 루트의 `run.bat`을 더블클릭하거나 터미널에서 실행합니다. `.venv`가 있으면 자동으로 활성화하고 `uvicorn backend.main:app --reload`를 띄웁니다.

```bat
run.bat
```

**직접 실행** (프로젝트 루트에서):

```bash
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

외부 접근을 허용할 때:

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

브라우저에서 `http://127.0.0.1:8000/`에 접속하면 대시보드가 열립니다. 서버가 시작되면 `backend/weather_logs.db`가 없을 경우 자동으로 생성됩니다.

## 데이터베이스 (SQLite)

- 파일: `backend/weather_logs.db` (자동 생성, git에서 제외)
- 테이블 `weather_logs`

| 컬럼          | 타입    | 설명                                  |
| ------------- | ------- | ------------------------------------- |
| `id`          | INTEGER | 기본 키 (자동 증가)                   |
| `temperature` | REAL    | 기온 (°C)                             |
| `condition`   | TEXT    | 날씨 상태 문구 (예: `강수 없음`, `비`) |
| `timestamp`   | TEXT    | 관측/수집 시각 (`YYYY-MM-DD HH:MM:SS`) |

- 대시보드의 새 관측값이 수집될 때마다 한 건씩 자동 적재됩니다 (5분 캐시 중에는 중복 적재하지 않습니다).
- 모든 쿼리는 파라미터 바인딩을 사용합니다.
- DB 적재에 실패해도 대시보드 응답은 유지되고, 에이전트 로그에 경고가 남습니다.

## API 요약

| Method | Path            | 설명                                                    |
| ------ | --------------- | ------------------------------------------------------- |
| GET    | `/`             | 대시보드 HTML (`frontend/index.html`)                   |
| GET    | `/api/weather`  | 현재 기상 데이터 + 온도 트렌드                          |
| POST   | `/api/sync`     | 기상 데이터 강제 동기화                                 |
| GET    | `/api/logs`     | 에이전트 로그 (`?limit=50`, 최대 200)                   |
| POST   | `/api/report`   | 텍스트 리포트 생성 (`{"title": "..."}`)                 |
| GET    | `/api/records`  | DB 기상 기록 조회 (`?limit=50&offset=0`, 최신순)        |
| POST   | `/api/records`  | DB에 기상 기록 직접 적재 (아래 본문 참고)               |

`POST /api/records` 본문 예시:

```json
{ "temperature": 12.5, "condition": "비", "timestamp": "2026-11-28 10:00:00" }
```

`timestamp`는 생략할 수 있으며, 생략 시 현재 시각(KST)이 사용됩니다. 값 범위(기온 -100~100, 상태 문구 1~50자)를 벗어나면 `422`를 반환합니다.

API 문서는 서버 실행 후 `http://127.0.0.1:8000/docs`에서 확인할 수 있습니다.

### 호출 예시

```bash
curl http://127.0.0.1:8000/api/weather
curl -X POST http://127.0.0.1:8000/api/sync
curl "http://127.0.0.1:8000/api/records?limit=10"
curl -X POST http://127.0.0.1:8000/api/records -H "Content-Type: application/json" -d "{\"temperature\": 12.5, \"condition\": \"비\"}"
curl -X POST http://127.0.0.1:8000/api/report -H "Content-Type: application/json" -d "{\"title\": \"일일 기상 리포트\"}"
```

## 설정 값

| 항목 | 위치 | 기본값 |
| ---- | ---- | ------ |
| 기상청 인증키 | 환경 변수 `KMA_SERVICE_KEY` | 없음 (데모 모드) |
| 관측 지점 | `backend/main.py`의 `LAT`, `LON`, `LOCATION_NAME` | 서울 시청 (37.5665, 126.9780) |
| 캐시 유지 시간 | `backend/main.py`의 `CACHE_TTL_SECONDS` | 300초 |
| DB 파일 경로 | `backend/database.py`의 `DB_PATH` | `backend/weather_logs.db` |

## GitHub 저장소

- 원격 저장소: https://github.com/baramosk/myAISky.git (`origin`)
- 브랜치: `main`

변경 사항 커밋 및 푸시 예시:

```bash
git add README.md .gitignore run.bat backend frontend
git status
git commit -m "refactor: backend/frontend 폴더 분리, SQLite 기상 기록 적재 및 run.bat 추가"
git push -u origin main
```

> `.mcp.json`, `.claude/`, `.env`, `*.db`는 로컬 설정/민감 정보이므로 커밋 대상에서 제외됩니다 (`.gitignore` 참고).

## 참고 사항

- 에이전트 로그와 온도 트렌드 차트 데이터는 메모리에 저장되므로 서버를 재시작하면 초기화됩니다. 기상 기록은 SQLite에 남아 재시작 후에도 유지됩니다.
- 초단기실황 데이터는 매시 40분 이후에 조회 가능하므로, 그 전에는 직전 정시 데이터를 사용합니다.
- 배경 이미지(`frontend/images/sky.jpg`)가 없으면 대시보드 배경이 단색으로 보입니다.
