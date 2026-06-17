@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   KGF W5 Pricing Service
echo   - เปิดทิ้งหน้าต่างนี้ไว้ (อย่าปิด) ระหว่างใช้งาน/โชว์
echo   - หยุด: กด Ctrl+C
echo   - URL: http://127.0.0.1:8000  (จาก n8n: http://172.23.16.1:8000)
echo ============================================================
".venv\Scripts\python.exe" -m uvicorn src.service.app:app --host 0.0.0.0 --port 8000
pause
