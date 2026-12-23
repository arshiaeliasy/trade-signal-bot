# -*- coding: utf-8 -*-
"""
تشخیص سریع — آیا این سرور می‌تواند کار کند؟

این فایل را در پنل FadeHost در تب Terminal اجرا کنید، یا روی هر
سروری که می‌خواهید ربات را آنجا بگذارید:

    python doctor.py

می‌گوید:
  • آیا پایتون درست است
  • آیا تلگرام در دسترس است و توکن معتبر است
  • آیا صرافی در دسترس است و کندل می‌دهد
  • آیا کاوه‌نگار (پیامک) در دسترس است و اعتبار دارد
  • آیا پوشه‌ی داده قابل نوشتن است

خروجی صفر یعنی همه‌چیز خوب است.
"""

from __future__ import annotations

import os
import socket
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

OK, WARN, BAD = "✅", "⚠️ ", "⛔️"


def line(mark: str, text: str) -> None:
    print(f"  {mark} {text}", flush=True)


def hr(t: str) -> None:
    print()
    print("─" * 66)
    print(f"  {t}")
    print("─" * 66)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 66)
    print("  تشخیص سلامت ربات سیگنال ترید")
    print("=" * 66)
    problems = 0

    # ---------------------------------------------------------------- پایتون
    hr("۱. پایتون")
    v = sys.version_info
    line(OK if v >= (3, 9) else BAD, f"نسخه: {sys.version.split()[0]}")
    if v < (3, 9):
        problems += 1
    line(OK, f"مسیر پروژه: {ROOT}")

    # ---------------------------------------------------------------- پوشه‌ی داده
    hr("۲. پوشه‌ی داده (state و لاگ)")
    from tradebot.config import data_dir
    d = data_dir()
    line(OK, f"پوشه: {d}")
    if os.environ.get("DATA_DIR") or os.environ.get("TRADEBOT_DATA_DIR"):
        line(OK, "DATA_DIR تنظیم شده — داده بین انتشارها حفظ می‌شود")
    else:
        line(WARN, "DATA_DIR تنظیم نشده. روی FadeHost مقدار /data بگذارید،")
        line(WARN, "وگرنه state.json در هر انتشار پاک می‌شود و سیگنال تکراری می‌آید.")
    try:
        test = os.path.join(d, ".write_test")
        with open(test, "w") as f:
            f.write("x")
        os.remove(test)
        line(OK, "پوشه قابل نوشتن است")
    except OSError as e:
        line(BAD, f"پوشه قابل نوشتن نیست: {e}")
        problems += 1

    # ---------------------------------------------------------------- DNS
    hr("۳. دسترسی شبکه (DNS)")
    hosts = {
        "api.telegram.org": "تلگرام",
        "api.wallex.ir": "والکس",
        "api.nobitex.ir": "نوبیتکس",
        "api.kavenegar.com": "کاوه‌نگار (پیامک)",
    }
    reachable = {}
    for host, label in hosts.items():
        try:
            ip = socket.gethostbyname(host)
            line(OK, f"{label:20} {host:22} -> {ip}")
            reachable[host] = True
        except OSError:
            line(WARN, f"{label:20} {host:22} -> حل نشد")
            reachable[host] = False

    # ---------------------------------------------------------------- تلگرام
    hr("۴. تلگرام")
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or os.environ.get("TRADEBOT_TOKEN")
             or os.environ.get("BOT_TOKEN") or "")
    if not token:
        try:
            from tradebot.config import Config, CONFIG_PATH
            token = Config.load(CONFIG_PATH).telegram_token
        except Exception:  # noqa: BLE001
            token = ""
    if not token:
        line(BAD, "توکن تلگرام پیدا نشد")
        line(WARN, "متغیر TELEGRAM_BOT_TOKEN را در پنل بگذارید")
        problems += 1
    elif not reachable.get("api.telegram.org"):
        line(BAD, "توکن هست ولی api.telegram.org در دسترس نیست")
        problems += 1
    else:
        try:
            from tradebot.tgclient import TelegramBot, TelegramError
            bot = TelegramBot(token, proxy=os.environ.get("TELEGRAM_PROXY", ""))
            me = bot.get_me()
            line(OK, f"توکن معتبر — @{me.get('username')} ({me.get('first_name')})")
        except TelegramError as e:
            line(BAD, f"اتصال تلگرام ناموفق: {str(e)[:110]}")
            problems += 1

    # ---------------------------------------------------------------- صرافی
    hr("۵. صرافی")
    try:
        from tradebot.config import Config, CONFIG_PATH
        cfg = Config.load(CONFIG_PATH)
    except Exception as e:  # noqa: BLE001
        line(BAD, f"تنظیمات خوانده نشد: {e}")
        cfg = None
    if cfg:
        line(OK, f"صرافی: {cfg.exchange}")
        streams = cfg.streams_enabled() or cfg.active_streams()
        for s in streams:
            line(OK, f"جریان «{s.name}»: {s.interval} | {', '.join(s.clean_pairs())}")
        try:
            from tradebot.exchanges import build_exchange
            ex = build_exchange(cfg.exchange)
            for s in streams[:1]:
                for pair in s.clean_pairs()[:3]:
                    t0 = time.time()
                    try:
                        cs = (ex.candles(pair, s.interval, 300)
                              if hasattr(ex, "candles")
                              else ex.daily_candles(pair, 300))
                        el = time.time() - t0
                        line(OK, f"{pair:10} {len(cs):>4} کندل در {el:.1f}s "
                                 f"| آخرین: {cs[-1].close:,.2f}")
                    except Exception as e:  # noqa: BLE001
                        line(BAD, f"{pair:10} {str(e)[:100]}")
                        problems += 1
        except Exception as e:  # noqa: BLE001
            line(BAD, f"صرافی ساخته نشد: {e}")
            problems += 1

    # ---------------------------------------------------------------- پیامک
    hr("۶. پیامک (اختیاری)")
    if cfg and cfg.sms_enabled and cfg.sms_api_key:
        if not reachable.get("api.kavenegar.com"):
            line(WARN, "کاوه‌نگار در دسترس نیست")
        else:
            try:
                from tradebot.alerts import KavenegarSms
                sms = KavenegarSms(cfg.sms_api_key, cfg.sms_sender,
                                   cfg.sms_receiver or "09120000000")
                line(OK, f"وضعیت حساب: {sms.credit_text()}")
                exp = sms.expiry_info()
                if exp and exp.get("expired"):
                    line(BAD, f"حساب کاوه‌نگار منقضی شده ({exp['date']:%Y-%m-%d})")
                    line(WARN, "در پنل کاوه‌نگار تمدید کنید")
                    problems += 1
                if not cfg.sms_receiver:
                    line(WARN, "شماره‌ی گیرنده (sms_receiver) تنظیم نشده — "
                               "پیامک ارسال نمی‌شود")
            except Exception as e:  # noqa: BLE001
                line(WARN, f"بررسی پیامک ناموفق: {str(e)[:90]}")
    else:
        line(WARN, "پیامک فعال نیست (اختیاری است)")

    # ---------------------------------------------------------------- نتیجه
    hr("نتیجه")
    if problems == 0:
        line(OK, "همه‌چیز خوب است. ربات می‌تواند کار کند.")
    else:
        line(BAD, f"{problems} مشکل پیدا شد — بالا را ببینید.")
        print()
        print("  اگر صرافی جواب نداد:")
        print("     • در FadeHost، تب Firewall ← «What was refused» را ببینید")
        print("     • فایروال پلن رایگان پورت ۴۴۳ را باز می‌گذارد، پس اگر")
        print("       رد شده، احتمالاً صرافی ترافیک خارج از ایران را بسته")
        print("     • راه‌حل: VPS ایرانی یا رزبری‌پای در خانه")
    print("=" * 66)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
