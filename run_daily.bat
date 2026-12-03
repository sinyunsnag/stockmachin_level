@echo off
rem 매일 아침 실행: 미국장 마감 후 스캔 → Claude 판단 → reports\분석리포트_날짜.docx
rem 작업 스케줄러에 등록하면 자동 실행됩니다 (운영가이드 5장 참고).
chcp 65001 >nul
cd /d "%~dp0"
if not exist logs mkdir logs
echo ==== %date% %time% ==== >> logs\daily.log
".venv\Scripts\python.exe" main.py scan >> logs\daily.log 2>&1
echo exit %errorlevel% >> logs\daily.log
