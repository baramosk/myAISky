@echo off
chcp 65001 >nul
rem ============================================================
rem  myAISky 백엔드 서버 실행 스크립트 (Windows)
rem  - 어느 위치에서 실행하든 프로젝트 루트로 이동합니다.
rem  - 가상환경(.venv)이 있으면 자동으로 활성화합니다.
rem  - 접속 주소: http://127.0.0.1:8000/
rem ============================================================
cd /d "%~dp0"

if exist ".venv\Scripts\activate.bat" (
    call ".venv\Scripts\activate.bat"
)

echo [myAISky] uvicorn backend.main:app 실행 중...
python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
pause
