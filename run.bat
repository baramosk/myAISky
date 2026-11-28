@echo off
chcp 65001 >nul
rem ============================================================
rem  myAISky 백엔드 서버 실행 스크립트 (Windows)
rem  - 프로젝트 전용 가상환경(.venv)을 사용합니다.
rem    없으면 자동으로 만들고 requirements.txt를 설치합니다.
rem  - 접속 주소: http://127.0.0.1:8000/
rem ============================================================
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [myAISky] 가상환경 .venv 폴더를 생성합니다...
    python -m venv .venv
    if errorlevel 1 (
        echo [오류] 가상환경 생성 실패. Python 3.9 이상이 설치되어 있는지 확인하세요.
        pause
        exit /b 1
    )
)

echo [myAISky] 의존성을 확인/설치합니다...
"%VENV_PY%" -m pip install -q -r requirements.txt
if errorlevel 1 (
    echo [오류] 의존성 설치 실패. 인터넷 연결을 확인하세요.
    pause
    exit /b 1
)

echo [myAISky] uvicorn backend.main:app 실행 중... (종료: Ctrl+C)
"%VENV_PY%" -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
pause
