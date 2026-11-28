"""
SQLite 기상 데이터 적재 허브.

- DB 파일: backend/weather_logs.db (최초 실행 시 자동 생성)
- 테이블: weather_logs (id, temperature, condition, timestamp)
- 모든 쿼리는 파라미터 바인딩(?)을 사용해 SQL 인젝션을 방지합니다.
- 연결은 호출마다 새로 열고 닫습니다 (FastAPI 동기 엔드포인트는 스레드 풀에서 실행되므로
  연결을 공유하지 않는 것이 안전합니다).
"""

import sqlite3
from contextlib import closing
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "weather_logs.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS weather_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    temperature REAL    NOT NULL,
    condition   TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_weather_logs_timestamp ON weather_logs (timestamp);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """DB 파일과 테이블이 없으면 생성합니다. 서버 시작 시 한 번 호출됩니다."""
    with closing(_connect()) as conn:
        with conn:  # 트랜잭션 (성공 시 commit, 실패 시 rollback)
            conn.executescript(_SCHEMA)


def insert_weather_log(temperature: float, condition: str, timestamp: str) -> int:
    """기상 기록 한 건을 적재하고 새로 생성된 id를 반환합니다."""
    with closing(_connect()) as conn:
        with conn:
            cur = conn.execute(
                "INSERT INTO weather_logs (temperature, condition, timestamp) VALUES (?, ?, ?)",
                (float(temperature), str(condition), str(timestamp)),
            )
            return int(cur.lastrowid)


def fetch_weather_logs(limit: int = 50, offset: int = 0) -> list:
    """최신순(id 내림차순)으로 기상 기록을 조회합니다."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT id, temperature, condition, timestamp FROM weather_logs "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (int(limit), int(offset)),
        ).fetchall()
    return [dict(row) for row in rows]


def count_weather_logs() -> int:
    """저장된 기상 기록 총 건수."""
    with closing(_connect()) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM weather_logs").fetchone()[0])
