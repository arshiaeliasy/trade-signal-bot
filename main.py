# -*- coding: utf-8 -*-
"""
نقطه‌ی ورود برای هاست (FadeHost، VPS، PythonAnywhere و ...).

چرا این فایل لازم است؟
    هاست‌ها معمولاً یک فایل مشخص را اجرا می‌کنند و انتظار دارند
    برنامه هرگز تمام نشود. این فایل همان کار را می‌کند و در برابر
    خطاهای موقت شبکه مقاوم است.

روش اجرا روی هاست:
    python main.py

متغیرهای محیطی قابل تنظیم در پنل هاست:
    TELEGRAM_BOT_TOKEN   توکن ربات (الزامی)
    TELEGRAM_USER_ID     آیدی عددی شما (اختیاری — خودکار شناسایی می‌شود)
    TELEGRAM_PROXY       پروکسی در صورت نیاز
    TRADEBOT_EXCHANGE    wallex | nobitex | binance   (پیش‌فرض: wallex)
    TRADEBOT_CAPITAL     سرمایه به تومان              (پیش‌فرض: 8000000)
    TRADEBOT_RISK        ریسک هر معامله به درصد       (پیش‌فرض: 1)
    DATA_DIR             پوشه‌ی داده‌های پایدار        (روی FadeHost: /data)
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from datetime import datetime

# مسیر پروژه را به sys.path اضافه می‌کنیم تا ماژول‌ها پیدا شوند
ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tradebot.bot import main as bot_main  # noqa: E402

# فاصله‌ی تلاش مجدد در صورت خروج غیرمنتظره (ثانیه)
RESTART_DELAY = 30
# حداکثر تلاش سریع پیاپی قبل از خواب طولانی
MAX_FAST_RETRIES = 5


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        print(f"[{ts}] {msg}", flush=True)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    log("=" * 60)
    log("  ربات سیگنال ترید — شروع")
    log("=" * 60)

    # --- بررسی تنظیمات ضروری ---
    token = (os.environ.get("TELEGRAM_BOT_TOKEN")
             or os.environ.get("TRADEBOT_TOKEN") or "")
    if not token:
        log("⚠️  متغیر TELEGRAM_BOT_TOKEN تنظیم نشده.")
        log("    در پنل هاست، آن را در بخش Environment Variables بگذارید.")
        log("    اگر فایل config.json دارید، از آن استفاده می‌شود.")

    data_dir = os.environ.get("DATA_DIR") or "(کنار کد)"
    log(f"  پوشه‌ی داده : {data_dir}")
    log(f"  صرافی       : {os.environ.get('TRADEBOT_EXCHANGE', 'wallex')}")
    log(f"  پایتون      : {sys.version.split()[0]}")
    log("")

    attempt = 0
    while True:
        try:
            # bot_main با کد ۰ یعنی خروج عادی (مثلاً Ctrl+C)
            code = bot_main(["--daemon"])
            if code == 0:
                log("ربات به‌طور عادی متوقف شد. خروج.")
                return 0
            log(f"ربات با کد {code} خارج شد.")
            attempt += 1
        except KeyboardInterrupt:
            log("خروج به‌درخواست کاربر.")
            return 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 0
            if code == 0:
                return 0
            log(f"خروج با کد {code}")
            attempt += 1
        except Exception:  # noqa: BLE001
            log("خطای پیش‌بینی‌نشده:")
            for line in traceback.format_exc().splitlines():
                log("   " + line)
            attempt += 1

        # عقب‌نشینی تدریجی: خطاهای پیاپی، فاصله را بیشتر می‌کنند
        if attempt <= MAX_FAST_RETRIES:
            delay = RESTART_DELAY
        else:
            delay = min(600, RESTART_DELAY * (attempt - MAX_FAST_RETRIES + 1))
        log(f"راه‌اندازی مجدد در {delay} ثانیه (تلاش {attempt})...")
        time.sleep(delay)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
