@echo off
chcp 65001 > nul
echo Dang dang ky tac vu tu dong cap nhat XSMB hang ngay luc 18:40...
schtasks /Create /TN "XSMB_Forecast_AutoUpdate" /TR "\"C:\Users\vinhmv\.gemini\antigravity\scratch\xsmb-forecast-app\.venv\Scripts\python.exe\" \"C:\Users\vinhmv\.gemini\antigravity\scratch\xsmb-forecast-app\auto_update.py\"" /SC DAILY /ST 18:40 /F
if %errorlevel%==0 (
    echo [OK] Da dang ky thanh cong Windows Task Scheduler: XSMB_Forecast_AutoUpdate (18:40 hang ngay)!
) else (
    echo [LOI] Khong the dang ky Task Scheduler. Hay thu chay voi quyen Administrator.
)
pause
