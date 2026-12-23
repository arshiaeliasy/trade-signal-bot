# -*- coding: utf-8 -*-
"""
راه‌اندازی روی هاست — فقط چیزهایی که برای ۲۴ ساعته کار کردن لازم است.

اجرا:
    python -m tradebot.deploy

این ابزار:
  ۱. بررسی می‌کند کد آماده‌ی استقرار است یا نه
  ۲. فایل .env.example می‌سازد (متغیرهای محیطی لازم)
  ۳. راهنمای دقیق استقرار را چاپ می‌کند

هیچ چیز روی هاست به‌طور خودکار آپلود نمی‌شود — شما کنترل کامل دارید.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.config import (CONFIG_PATH, Config, data_dir, default_streams,
                            interval_minutes)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def hr(t=""):
    print()
    print("=" * 68)
    if t:
        print(f"  {t}")
        print("=" * 68)


def check_files():
    hr("۱. بررسی فایل‌های لازم برای استقرار")
    needed = {
        "main.py": "نقطه‌ی ورود برای هاست",
        "requirements.txt": "فهرست وابستگی‌ها (خالی — فقط استاندارد پایتون)",
        "tradebot/": "کد ربات",
    }
    ok = True
    for name, desc in needed.items():
        p = os.path.join(ROOT, name)
        exists = os.path.exists(p)
        print(f"  {'✅' if exists else '⛔️'} {name:22} {desc}")
        if not exists:
            ok = False
    return ok


def write_env_example(cfg: Config) -> str:
    hr("۲. ساخت فایل .env.example")
    streams = cfg.streams_enabled() or cfg.active_streams()
    stream_note = "، ".join(f"{s.name}={s.interval}" for s in streams)
    # کلید واقعی را در فایل نمونه نمی‌گذاریم (امنیت)
    sms_key_hint = "کلید-API-کاوه‌نگار" if cfg.sms_api_key else ""
    sms_to = cfg.sms_receiver or ""

    content = f"""# متغیرهای محیطی ربات — این‌ها را در پنل هاست بگذارید
# ⚠️ این فایل نمونه است و جای توکن واقعی ندارد.
#    برای امنیت: توکن واقعی را در پنل هاست بگذارید، نه در فایل.
#    اگر می‌خواهید فایل .env واقعی بسازید، آن را در .gitignore نگه دارید.

# --- الزامی ---
TELEGRAM_BOT_TOKEN=توکن-ربات-را-اینجا-بگذارید

# --- پیشنهادی ---
# آیدی عددی شما. اگر خالی بگذارید، ربات خودش از پیام‌های شما پیدا می‌کند.
TELEGRAM_USER_ID=

# اگر تلگرام بدون پروکسی در دسترس است، این را خالی بگذارید
TELEGRAM_PROXY=

# --- صرافی و سرمایه ---
TRADEBOT_EXCHANGE={cfg.exchange}
TRADEBOT_CAPITAL={int(cfg.capital)}
TRADEBOT_RISK={cfg.risk_per_trade_pct}
TRADEBOT_PAIRS={','.join(cfg.pairs_clean)}

# --- پوشه‌ی داده‌های پایدار ---
# روی FadeHost مقدار /data را بگذارید تا state.json بین انتشارها بماند
DATA_DIR=

# --- پیامک (اختیاری) ---
# برای هشدارهای مهم وقتی اینترنت قطع است. اگر پر کنید، خودکار فعال می‌شود.
# ⚠️ باید در پنل کاوه‌نگار یک «خط فرستنده» داشته باشید، وگرنه خطای ۴۱۲ می‌دهد.
TRADEBOT_SMS_KEY={sms_key_hint}
TRADEBOT_SMS_TO={sms_to}
TRADEBOT_SMS_SENDER=

# --- جریان‌های سیگنال (فقط برای اطلاع) ---
# {stream_note}
"""
    path = os.path.join(ROOT, ".env.example")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  ✅ ساخته شد: {path}")
    except OSError as e:
        print(f"  ⛔️ ساخته نشد: {e}")
    print()
    print("  محتوای فایل:")
    for line in content.splitlines():
        print(f"    {line}" if line.strip() and not line.startswith("#") else f"  {line}")
    return path


def print_guide(cfg: Config) -> None:
    hr("۳. راهنمای استقرار روی FadeHost (رایگان، ۲۴ ساعته)")

    streams = cfg.streams_enabled() or cfg.active_streams()
    stream_lines = "\n".join(
        f"       • {s.name}: تایم‌فریم {s.interval}، ساعت {s.push_time}، "
        f"نمادها {', '.join(s.clean_pairs())}"
        for s in streams
    )

    print(f"""
  ── قدم ۱: کد را در GitHub بگذارید ──

  ۱. در github.com یک مخزن **خصوصی** بسازید (Private)
     ⚠️ خصوصی باشد، چون config.json ممکن است توکن داشته باشد.
  ۲. پوشه‌ی «{os.path.basename(ROOT)}» را در آن آپلود کنید.
     ⚠️ فایل config.json را آپلود **نکنید** — توکن در پنل هاست می‌رود.
     در .gitignore از قبل نادیده گرفته شده است.

  ── قدم ۲: حساب FadeHost بسازید ──

  ۱. بروید به: https://laplace.fadehost.com/register?intent=bot
  ۲. با ایمیل ثبت‌نام کنید (کارت اعتباری لازم نیست)
  ۳. پلن **Free** را انتخاب کنید:
       • ۲۵۶ مگابایت رم  — برای این ربات کافی است
       • ۳ گیگابایت دیسک
       • ۲۴ ساعته روشن، بدون خواب
       • فقط یک ربات رایگان

  ── قدم ۳: ربات را مستقر کنید ──

  ۱. در پنل: Apps ← Host something ← Telegram bot
  ۲. مخزن GitHub خود را انتخاب کنید
  ۳. فایل شروع (Start file):        main.py
  ۴. دستور اجرا (Run command):      python main.py
     (اگر فیلد جدا ندارد، فقط main.py را بدهید)

  ── قدم ۴: متغیرهای محیطی را بگذارید ──

  در پنل، بخش Environment Variables را باز کنید و این‌ها را بگذارید:

     TELEGRAM_BOT_TOKEN = {cfg.telegram_token[:12] + '...' if cfg.telegram_token else 'توکن-شما'}
     TELEGRAM_USER_ID   = {cfg.telegram_user_id or 'خالی بگذارید'}
     DATA_DIR           = /data
     TRADEBOT_EXCHANGE  = {cfg.exchange}
     TRADEBOT_CAPITAL   = {int(cfg.capital)}
     TRADEBOT_RISK      = {cfg.risk_per_trade_pct}

  ⚠️ DATA_DIR=/data خیلی مهم است: روی FadeHost پوشه‌ی کد در هر انتشار
     پاک می‌شود، ولی /data می‌ماند. بدون این، state.json پاک می‌شود و
     ربات فراموش می‌کند امروز سیگنال فرستاده یا نه.

  ── قدم ۵: بررسی ──

  ۱. در پنل، Console را باز کنید
  ۲. باید ببینید: «ربات متصل شد: @...»
  ۳. در تلگرام به ربات /start بزنید
  ۴. ربات باید آیدی شما را ذخیره کند و پیام خوش‌آمد بفرستد
  ۵. /status را بزنید تا مطمئن شوید همه‌چیز کار می‌کند

  ── جریان‌های سیگنال شما ──

{stream_lines}

  پس از استقرار، ربات ۲۴ ساعته کار می‌کند و لپ‌تاپ شما آزاد است.
""")


def print_alternatives() -> None:
    hr("۴. اگر FadeHost جواب نداد — گزینه‌های دیگر")
    print("""
  ⚠️ نکته‌ی مهم درباره‌ی همه‌ی هاست‌های خارجی:
     سرورهای آن‌ها بیرون از ایران است. صرافی‌های ایرانی
     (نوبیتکس، والکس) معمولاً ترافیک خارج از ایران را مسدود می‌کنند.
     پس **حتماً قبل از پرداخت پول، اتصال به صرافی را تست کنید.**

     راه تست: بعد از استقرار، در تلگرام /status بزنید. اگر خطای
     «دریافت کندل ناموفق» داد، سرور به صرافی دسترسی ندارد.

  ── گزینه‌ها به ترتیب هزینه ──

  ۱. FadeHost رایگان        ۲۵۶MB، ۲۴ ساعته     صفر تومان
     مناسب: تست کردن، شروع

  ۲. FadeHost Starter      ۱GB، vCPU کامل      ~۳ دلار/ماه
     مناسب: اگر رایگان کند بود

  ۳. VPS ایرانی            هر مقدار            ~۱۵۰ تا ۴۰۰ هزار تومان/ماه
     مزیت: **به صرافی‌های ایرانی دسترسی دارد** ← مهم‌ترین مزیت
     نمونه: آروان، ابرآروان، پارس‌پک، ایران‌سرور

  ۴. رزبری‌پای در خانه      هر مقدار            یک‌بار خرید
     مزیت: به صرافی ایرانی دسترسی دارد، بدون هزینه‌ی ماهانه
     ⚠️ برق و اینترنت خانه قطع شود، ربات هم قطع می‌شود

  ── توصیه‌ی من ──

  اگر صرافی شما **والکس** است: FadeHost رایگان را اول امتحان کنید.
  اگر صرافی شما **نوبیتکس** است: احتمالاً به VPS ایرانی نیاز دارید،
  چون سرورهای خارجی معمولاً به نوبیتکس دسترسی ندارند.
""")


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 68)
    print("  آماده‌سازی برای اجرای ۲۴ ساعته روی هاست")
    print("=" * 68)
    print(f"  پوشه‌ی پروژه : {ROOT}")
    print(f"  پوشه‌ی داده  : {data_dir()}")
    print(f"  زمان         : {datetime.now():%Y-%m-%d %H:%M}")

    ok = check_files()
    cfg = Config.load(CONFIG_PATH)

    print()
    print(f"  صرافی        : {cfg.exchange}")
    print(f"  نمادها       : {', '.join(cfg.pairs_clean)}")
    print(f"  سرمایه       : {cfg.capital:,.0f} تومان")
    print(f"  ریسک         : {cfg.risk_per_trade_pct}%")
    print(f"  توکن تلگرام  : {'✅ تنظیم شده' if cfg.telegram_token else '⛔️ خالی'}")
    print(f"  آیدی کاربر   : {cfg.telegram_user_id or '⬜ خالی (خودکار شناسایی می‌شود)'}")

    if not cfg.telegram_token:
        print()
        print("  ⛔️ توکن تلگرام تنظیم نشده. اول این را بزنید:")
        print("       python -m tradebot.setup")

    write_env_example(cfg)
    print_guide(cfg)
    print_alternatives()

    hr("خلاصه")
    if ok and cfg.telegram_token:
        print("  ✅ کد آماده‌ی استقرار است. راهنمای بالا را قدم‌به‌قدم دنبال کنید.")
        print()
        print("  یادآوری: قبل از اینکه پول واقعی وارد کنید،")
        print("           در تلگرام /status بزنید و مطمئن شوید صرافی جواب می‌دهد.")
    else:
        if not ok:
            print("  ⛔️ بعضی فایل‌های لازم نیستند. بالای همین خروجی را ببینید.")
        if not cfg.telegram_token:
            print("  ⛔️ توکن تلگرام را تنظیم کنید.")
    print("=" * 68)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
