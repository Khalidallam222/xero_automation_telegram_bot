@echo off
title Xero Bot Watchdog
cd /d "%~dp0"
:loop
echo Starting Bot...
python telegram_bot.py
echo ----------------------------------------
echo ⚠️ Bot crashed! Restarting in 5s...
echo ----------------------------------------
timeout /t 5 >nul
goto loop