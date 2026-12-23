# -*- coding: utf-8 -*-
"""
تشخیص سلامت — قابل استفاده از تلگرام و ترمینال.

چرا این ماژول جدا شد؟ چون کاربر FadeHost به Terminal دسترسی ندارد
(پلن پولی است). پس تشخیص باید از داخل خود ربات و از طریق تلگرام
قابل اجرا باشد.

استفاده از ربات:
    bot.diagnose()   ->  متن آماده برای تلگرام

استفاده از ترمینال:
    python doctor.py
"""

from __future__ import annotations

import os
import socket
import sys
import time
from datetime import datetime, timezone
from typing import List, Optional, Tuple

try:
    from .config import IRAN_TZ, Config, data_dir, interval_minutes
except ImportError:  # اجرای مستقیم
    from config import IRAN_TZ, Config, data_dir, interval_minutes  # type: ignore

OK = "✅"
WARN = "⚠️"
BAD = "⛔️"

HOSTS = {
    "api.telegram.org": "تلگرام",
    "api.wallex.ir": "والکس",
    "api.nobitex.ir": "نوبیتکس",
    "api.kavenegar.com": "کاوه‌نگار",
}


def check_dns(hosts=None) -> List[Tuple[str, str, Optional[str]]]:
    """خروجی: [(میزبان، نام، آی‌پی یا None)]"""
    out = []
    for host, label in (hosts or HOSTS).items():
        try:
            ip = socket.gethostbyname(host)
        except OSError:
            ip = None
        out.append((host, label, ip))
    return out


def check_data_dir() -> Tuple[bool, bool, str]:
    """
    خروجی: (قابل نوشتن؟، DATA_DIR تنظیم شده؟، مسیر)
    """
    d = data_dir()
    env_set = bool(os.environ.get("DATA_DIR") or os.environ.get("TRADEBOT_DATA_DIR"))
    try:
        test = os.path.join(d, ".write_test")
        with open(test, "w", encoding="utf-8") as f:
            f.write("x")
        os.remove(test)
        writable = True
    except OSError:
        writable = False
    return writable, env_set, d


def diagnose(cfg: Config, exchange=None, tg=None, bot=None) -> str:
    """
    گزارش تشخیص کامل، آماده برای فرستادن در تلگرام.

    پارامترها اختیاری‌اند تا هم از ربات و هم از ترمینال کار کند.
    """
    lines: List[str] = []
    problems = 0
    warns = 0

    lines.append("🩺 <b>تشخیص سلامت ربات</b>")
    lines.append(f"<code>{datetime.now(IRAN_TZ):%Y-%m-%d %H:%M}</code> (وقت ایران)")
    lines.append("─" * 28)

    # ---------------------------------------------------------------- پایتون
    v = sys.version_info
    lines.append(f"{OK if v >= (3, 9) else BAD} پایتون "
                 f"{sys.version.split()[0]}")
    if v < (3, 9):
        problems += 1

    # ---------------------------------------------------------------- پوشه‌ی داده
    writable, env_set, d = check_data_dir()
    if writable:
        lines.append(f"{OK} پوشه‌ی داده: <code>{d}</code>")
    else:
        lines.append(f"{BAD} پوشه‌ی داده قابل نوشتن نیست: <code>{d}</code>")
        problems += 1
    if env_set:
        lines.append(f"{OK} DATA_DIR تنظیم شده — داده بین انتشارها می‌ماند")
    else:
        lines.append(f"{WARN} DATA_DIR تنظیم نشده")
        lines.append("   <i>روی هاست، state.json با هر انتشار پاک می‌شود</i>")
        warns += 1

    # ---------------------------------------------------------------- شبکه
    lines.append("")
    lines.append("<b>دسترسی شبکه</b>")
    for host, label, ip in check_dns():
        if ip:
            lines.append(f"{OK} {label}: <code>{ip}</code>")
        else:
            lines.append(f"{WARN} {label}: حل نشد")
            warns += 1

    # ---------------------------------------------------------------- تلگرام
    lines.append("")
    lines.append("<b>تلگرام</b>")
    if tg is None:
        if not cfg.telegram_token:
            lines.append(f"{BAD} توکن تنظیم نشده")
            problems += 1
        else:
            try:
                from .tgclient import TelegramBot, TelegramError
                t = TelegramBot(cfg.telegram_token, proxy=cfg.telegram_proxy)
                me = t.get_me()
                lines.append(f"{OK} متصل — @{me.get('username')}")
            except Exception as e:  # noqa: BLE001
                lines.append(f"{BAD} اتصال ناموفق: <code>{str(e)[:80]}</code>")
                problems += 1
    else:
        uname = getattr(tg, "username", None) or getattr(tg, "fetch_username", lambda: None)()
        lines.append(f"{OK} متصل" + (f" — @{uname}" if uname else ""))
    if not cfg.telegram_user_id:
        lines.append(f"{WARN} آیدی کاربر تنظیم نشده — ربات به همه جواب می‌دهد")
        warns += 1

    # ---------------------------------------------------------------- صرافی
    lines.append("")
    lines.append("<b>صرافی</b>")
    lines.append(f"صرافی: <b>{cfg.exchange}</b>")
    streams = cfg.streams_enabled() or cfg.active_streams()
    for s in streams:
        lines.append(f"  • {s.name}: {s.interval} | {s.push_time} | "
                     f"{len(s.clean_pairs())} نماد")

    if exchange is None:
        try:
            from .exchanges import build_exchange
            exchange = build_exchange(cfg.exchange)
        except Exception as e:  # noqa: BLE001
            lines.append(f"{BAD} ساخت صرافی ناموفق: <code>{str(e)[:80]}</code>")
            problems += 1
            exchange = None

    if exchange is not None and streams:
        s0 = streams[0]
        ok_count = 0
        for pair in s0.clean_pairs():
            t0 = time.time()
            try:
                cs = (exchange.candles(pair, s0.interval, 300)
                      if hasattr(exchange, "candles")
                      else exchange.daily_candles(pair, 300))
                el = time.time() - t0
                lines.append(f"{OK} {pair}: {len(cs)} کندل در {el:.1f}s")
                ok_count += 1
            except Exception as e:  # noqa: BLE001
                lines.append(f"{BAD} {pair}: <code>{str(e)[:70]}</code>")
                problems += 1
        if ok_count == 0:
            lines.append("")
            lines.append(f"{BAD} <b>سرور به صرافی دسترسی ندارد.</b>")
            lines.append("در FadeHost تب <b>Firewall</b> ← «What was refused» "
                         "را ببینید.")

    # ---------------------------------------------------------------- قیمت
    if exchange is not None and bot is not None:
        try:
            streams_pairs = streams[0].clean_pairs() if streams else []
            if streams_pairs:
                q = bot.live_price(streams_pairs[0])
                if q:
                    lines.append(f"{OK} قیمت زنده {streams_pairs[0]}: "
                                 f"{q.price:,.0f} ({bot.prices.age_text(streams_pairs[0])})")
                else:
                    lines.append(f"{WARN} قیمت زنده خوانده نشد")
                    warns += 1
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- پیامک
    lines.append("")
    lines.append("<b>پیامک</b> <i>(اختیاری)</i>")
    if not (cfg.sms_enabled and cfg.sms_api_key):
        lines.append(f"{WARN} غیرفعال — تلگرام کار می‌کند، پس مشکلی نیست")
    else:
        if not cfg.sms_receiver:
            lines.append(f"{BAD} شماره‌ی گیرنده تنظیم نشده")
            problems += 1
        try:
            from .alerts import KavenegarSms
            sms = KavenegarSms(cfg.sms_api_key, cfg.sms_sender, cfg.sms_receiver)
            lines.append(f"وضعیت: {sms.credit_text()}")
            exp = sms.expiry_info() if hasattr(sms, "expiry_info") else None
            # پیامک اختیاری است، پس این‌ها «مشکل جدی» نیستند — فقط هشدار
            if exp and exp.get("expired"):
                lines.append(f"{WARN} حساب کاوه‌نگار منقضی شده — تمدید کنید")
                warns += 1
            elif exp and exp.get("days_left") is not None and exp["days_left"] <= 14:
                lines.append(f"{WARN} {exp['days_left']} روز تا انقضا")
                warns += 1
            if not cfg.sms_sender:
                lines.append(f"{WARN} خط فرستنده تنظیم نشده — ارسال با خطای ۴۱۲ "
                             f"رد می‌شود")
                lines.append("   <i>در پنل کاوه‌نگار یک خط بسازید</i>")
                warns += 1
        except Exception as e:  # noqa: BLE001
            lines.append(f"{WARN} بررسی ناموفق: <code>{str(e)[:60]}</code>")
            warns += 1

    # ---------------------------------------------------------------- وضعیت اجرا
    if bot is not None:
        lines.append("")
        lines.append("<b>وضعیت اجرا</b>")
        try:
            positions = [p for p in bot._positions() if p.status == "open"]
            lines.append(f"پوزیشن باز: {len(positions)}")
            lines.append(f"پایش: {'روشن' if cfg.monitor_enabled else 'خاموش'} "
                         f"(هر {cfg.monitor_interval_minutes} دقیقه)")
            ws = cfg.streams_enabled()
            for s in ws:
                nxt = bot.next_stream_time(s)
                lines.append(f"ارسال بعدی «{s.name}»: {nxt:%Y-%m-%d %H:%M}")
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- نتیجه
    lines.append("")
    lines.append("─" * 28)
    if problems == 0 and warns == 0:
        lines.append(f"{OK} <b>همه‌چیز سالم است.</b> ربات آماده‌ی کار است.")
    elif problems == 0:
        lines.append(f"{OK} <b>ربات کار می‌کند.</b> {warns} هشدار جزئی.")
    else:
        lines.append(f"{BAD} <b>{problems} مشکل جدی پیدا شد.</b>")
        if warns:
            lines.append(f"و {warns} هشدار جزئی.")
    return "\n".join(lines)
