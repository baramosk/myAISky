# myAISky

AI Weather & Agent Monitoring Dashboard

실시간 기상 데이터를 받아와 감성적인 대시보드 UI로 보여주는 FastAPI 미니 백엔드입니다. 기상청 초단기실황 API를 연동하며, 키가 없으면 데모 데이터로 동작합니다.

## 주요 기능

- **대시보드 (`/`)**: 현재 기온, 습도, 풍속, 강수 상태 카드와 온도 트렌드 차트, AI 에이전트 로그 패널, 수동 제어 패널을 제공합니다.
- **기상 데이터 조회 (`/api/weather`)**: 현재 기상 데이터와 온도 기록을 JSON으로 반환합니다. 5분간 캐시합니다.
- **데이터 동기화 (`POST /api/sync`)**: 기상 데이터를 즉시 다시 가져옵니다.
- **에이전트 로그 (`/api/logs`)**: 최근 에이전트 및 시스템 이벤트를 반환합니다.
- **리포트 생성 (`POST /api/report`)**: 현재 상태와 온도 통계(최저/최고/평균)를 요약한 텍스트를 만듭니다.

## 프로젝트 구조

```
myAISky/
├── app.py              # FastAPI 백엔드 + 대시보드 HTML
├── requirements.txt    # 의존성 목록
├── .env.example        # 환경 변수 예시
├── .gitignore
├── images/
│   └── sky.jpg         # 배경 이미지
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

로컬 개발용 (자동 재시작):

```bash
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

샌드박스 등 외부 접근을 허용할 때:

```bash
uvicorn app:app --host 0.0.0.0 --port 8000
```

브라우저에서 `http://127.0.0.1:8000/`에 접속하면 대시보드가 열립니다.

## API 요약

| Method | Path            | 설명                                   |
| ------ | --------------- | -------------------------------------- |
| GET    | `/`             | 대시보드 HTML                          |
| GET    | `/api/weather`  | 현재 기상 데이터 + 온도 트렌드         |
| POST   | `/api/sync`     | 기상 데이터 강제 동기화                |
| GET    | `/api/logs`     | 에이전트 로그 (`?limit=50`, 최대 200)  |
| POST   | `/api/report`   | 텍스트 리포트 생성 (`{"title": "..."}`) |

API 문서는 서버 실행 후 `http://127.0.0.1:8000/docs`에서 확인할 수 있습니다.

### 호출 예시

```bash
curl http://127.0.0.1:8000/api/weather
curl -X POST http://127.0.0.1:8000/api/sync
curl -X POST http://127.0.0.1:8000/api/report -H "Content-Type: application/json" -d "{\"title\": \"일일 기상 리포트\"}"
```

## 설정 값

| 항목 | 위치 | 기본값 |
| ---- | ---- | ------ |
| 기상청 인증키 | 환경 변수 `KMA_SERVICE_KEY` | 없음 (데모 모드) |
| 관측 지점 | `app.py`의 `LAT`, `LON`, `LOCATION_NAME` | 서울 시청 (37.5665, 126.9780) |
| 캐시 유지 시간 | `app.py`의 `CACHE_TTL_SECONDS` | 300초 |

## 참고 사항

- 에이전트 로그, 온도 기록은 메모리에 저장되므로 서버를 재시작하면 초기화됩니다.
- 초단기실황 데이터는 매시 40분 이후에 조회 가능하므로, 그 전에는 직전 정시 데이터를 사용합니다.
- 배경 이미지(`images/sky.jpg`)가 없으면 대시보드 배경이 단색으로 보입니다. 서버는 `images/` 폴더가 있어야 시작됩니다.
