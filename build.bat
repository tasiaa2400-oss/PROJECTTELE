@echo off
echo ==========================================
echo Mulai build scrapetele_gui_final.exe ...
echo ==========================================

pyinstaller --onefile --windowed --name scrapetele_gui_final ^
  --hidden-import=telethon ^
  --hidden-import=cryptography.hazmat ^
  --hidden-import=pytz ^
  scrapetele_gui_final.py

echo.
echo ==========================================
echo Build selesai! Cek folder "dist" untuk file scrapetele_gui_final.exe
echo ==========================================
pause
