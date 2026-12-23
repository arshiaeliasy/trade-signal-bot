@echo off
chcp 65001 >nul
title ربات سیگنال ترید
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1

REM مسیر پایتون همراه DeepSeek Harness
set PY="~\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

REM اگر پایتون سیستمی دارید، خط بالا را با خط زیر عوض کنید:
REM set PY=python

if not exist "config.json" (
  echo.
  echo [!] فایل config.json پیدا نشد.
  echo     اول این را بزنید:  python -m tradebot.setup
  echo.
  pause
  exit /b 1
)

echo ============================================================
echo   بررسی تنظیمات و اتصال‌ها
echo ============================================================
%PY% -m tradebot.bot --test
if errorlevel 1 (
  echo.
  echo [!] بررسی اتصال‌ها مشکل داشت. پیام بالا را بخوانید.
  echo.
  pause
  exit /b 1
)

echo.
echo ============================================================
echo   ربات در حال اجراست
echo.
echo   - خروج: Ctrl+C  یا بستن این پنجره
echo   - پیام‌ها به تلگرام @arshiasignalbot می‌آیند
echo   - لاگ در پوشه logs ذخیره می‌شود
echo.
echo   ⚠️  تا وقتی این پنجره باز است ربات کار می‌کند.
echo       اگر ببندید، هشدار حد ضرر/حد سود نمی‌آید.
echo ============================================================
echo.

:loop
%PY% -m tradebot.bot --daemon
set CODE=%errorlevel%

if %CODE%==0 goto done

echo.
echo [!] ربات با کد %CODE% متوقف شد. راه‌اندازی مجدد در ۳۰ ثانیه...
echo     (برای توقف کامل، Ctrl+C را بزنید)
timeout /t 30 /nobreak >nul
goto loop

:done
echo.
echo ربات به‌طور عادی متوقف شد.
pause
