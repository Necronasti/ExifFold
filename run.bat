@echo off
rem Launch ExifFold Organizer without leaving a console window behind.
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw -m exiffold
) else (
    python -m exiffold
)
