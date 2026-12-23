# -*- coding: utf-8 -*-
"""
راه‌اندازی گام‌به‌گام — بدون ویرایش دستی JSON.

اجرا:
    python -m tradebot.setup
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.config import CONFIG_PATH, Config
from tradebot.exchanges import ExchangeError, build_exchange

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def hr(t=""):
    print()
    print("─" * 66)
    if t:
        print(f"  {t}")
        print("─" * 66)


def ask(prompt, default=""):
    d = f" [{default}]" if default else ""
    try:
        v = input(f"{prompt}{d}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return v or default


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 66)
    print("  راه‌اندازی ربات سیگنال ترید")
    print("=" * 66)
    print("  این برنامه فقط config.json را می‌سازد. هیچ چیز دیگری تغییر نمی‌کند.")

    cfg = Config.load(CONFIG_PATH)

    # ---------------------------------------------------------------- صرافی
    hr("گام ۱ از ۴ — صرافی")
    print("  کدام صرافی؟")
    print("    1 = والکس (تست‌شده، پیشنهادی)")
    print("    2 = نوبیتکس")
    print("    3 = هر دو را تست کن، بعد تصمیم بگیر")
    pick = ask("  انتخاب", "1")

    if pick == "3":
        print()
        from tradebot.discover import main as discover_main
        discover_main(["--only", "wallex"])
        discover_main(["--only", "nobitex"])
        pick = ask("\n  حالا کدام؟ (1=والکس  2=نوبیتکس)", "1")

    if pick == "2":
        cfg.exchange = "nobitex"
        default_pairs = "BTCIRT,ETHIRT,SOLIRT"
    else:
        cfg.exchange = "wallex"
        default_pairs = "BTCTMN,ETHTMN,SOLTMN"

    print(f"\n  صرافی انتخاب‌شده: {cfg.exchange}")

    # ---------------------------------------------------------------- نمادها
    hr("گام ۲ از ۴ — نمادها")
    print(f"  نمادهای پیشنهادی: {default_pairs}")
    print("  اگر نمی‌دانید، فقط Enter بزنید.")
    pairs_in = ask("  نمادها (با کاما)", default_pairs)
    cfg.pairs = [p.strip().upper() for p in pairs_in.split(",") if p.strip()]

    # ---------------------------------------------------------------- سرمایه
    hr("گام ۳ از ۴ — سرمایه و ریسک")
    print("  ⚠️ فقط پولی که توان از دست دادنش را دارید.")
    cap_in = ask("  سرمایه به تومان", "8000000")
    try:
        cfg.capital = float(cap_in.replace(",", ""))
    except ValueError:
        print("  عدد نامعتبر؛ ۸٬۰۰۰٬۰۰۰ در نظر گرفته شد.")
        cfg.capital = 8_000_000.0

    print()
    print("  ریسک هر معامله (درصد):")
    print("    1 = محافظه‌کارانه (پیشنهادی برای شروع)")
    print("    2 = متوسط")
    risk_in = ask("  ریسک", "1")
    try:
        cfg.risk_per_trade_pct = float(risk_in)
    except ValueError:
        cfg.risk_per_trade_pct = 1.0
    if cfg.risk_per_trade_pct > 2:
        print(f"  ⚠️ {cfg.risk_per_trade_pct}٪ بالاست. با ریسک بالا، افت سرمایه هم بزرگ می‌شود.")
        if ask("  مطمئنید؟ (y/n)", "n").lower() != "y":
            cfg.risk_per_trade_pct = 1.0
            print("  روی ۱٪ تنظیم شد.")

    # ---------------------------------------------------------------- کارمزد
    hr("گام ۳ب — کارمزد")
    print("  کارمزد رفت‌وبرگشت کامل (خرید + فروش) به درصد.")
    print("  از پنل صرافی خودتان بردارید. اگر نمی‌دانید، Enter بزنید.")
    fee_in = ask("  کارمزد ٪", "0.7")
    try:
        cfg.fee_pct = float(fee_in)
    except ValueError:
        cfg.fee_pct = 0.7

    # ---------------------------------------------------------------- تلگرام
    hr("گام ۴ از ۴ — تلگرام")
    print("  توکن ربات را از @BotFather بگیرید:")
    print("    1. در تلگرام به @BotFather پیام بدهید")
    print("    2. /newbot را بزنید")
    print("    3. نام و یوزرنیم بدهید")
    print("    4. توکن را کپی کنید (شکل: 123456789:AAE...)")
    print()
    token = ask("  توکن (خالی = بعداً)", "")
    if token:
        cfg.telegram_token = token.strip()

    print()
    print("  پروکسی: از ایران معمولاً لازم است.")
    print("  نمونه: socks5://127.0.0.1:1080  یا  http://127.0.0.1:8080")
    print("  اگر تلگرام بدون پروکسی کار می‌کند، خالی بگذارید.")
    proxy = ask("  پروکسی", "")
    cfg.telegram_proxy = proxy.strip()

    # ---------------------------------------------------------------- ذخیره
    cfg.interval = "1d"
    cfg.monitor_enabled = True
    cfg.monitor_interval_minutes = 5
    cfg._path = CONFIG_PATH
    cfg.save(CONFIG_PATH)

    hr("ذخیره شد")
    print(f"  فایل: {CONFIG_PATH}")
    print(f"  صرافی     : {cfg.exchange}")
    print(f"  نمادها    : {', '.join(cfg.pairs_clean)}")
    print(f"  تایم‌فریم  : {cfg.interval}")
    print(f"  سرمایه    : {cfg.capital:,.0f} تومان")
    print(f"  ریسک      : {cfg.risk_per_trade_pct}%  (= {cfg.capital*cfg.risk_per_trade_pct/100:,.0f} تومان)")
    print(f"  کارمزد    : {cfg.fee_pct}%")
    print(f"  توکن      : {'✅ تنظیم شد' if cfg.telegram_token else '⬜ خالی — بعداً بگذارید'}")
    print(f"  پروکسی    : {cfg.telegram_proxy or 'ندارد'}")

    # ---------------------------------------------------------------- آزمون
    hr("آزمون اتصال صرافی")
    try:
        ex = build_exchange(cfg.exchange)
        ok = 0
        for pair in cfg.pairs_clean:
            try:
                cs = ex.candles(pair, cfg.interval, 300) if hasattr(ex, "candles") \
                    else ex.daily_candles(pair, 300)
                last = cs[-1].close
                print(f"  ✅ {pair:<10} {len(cs):>4} کندل | آخرین قیمت: {last:,.0f}")
                ok += 1
            except Exception as e:
                print(f"  ⛔️ {pair:<10} {str(e)[:80]}")
        print(f"\n  {ok}/{len(cfg.pairs_clean)} نماد در دسترس")
        if ok == 0:
            print("\n  ⚠️ هیچ نمادی جواب نداد. نام نمادها را بررسی کنید،")
            print("     یا فیلترشکن را خاموش کنید (صرافی‌های ایرانی ترافیک خارج را می‌بندند).")
    except (ExchangeError, Exception) as e:
        print(f"  ⛔️ {e}")

    # ---------------------------------------------------------------- بعدی
    hr("قدم بعدی")
    if not cfg.telegram_token:
        print("  ۱. توکن تلگرام را در config.json بگذارید")
    print("  ۲. این را بزنید تا همه‌چیز بررسی شود:")
    print("       python -m tradebot.bot --test")
    print("  ۳. این را بزنید تا سیگنال‌ها را ببینید (بدون ارسال):")
    print("       python -m tradebot.bot --signal-text")
    print("  ۴. وقتی مطمئن شدید:")
    print("       python -m tradebot.bot")
    print()
    print("  ⚠️ دو هفته اول را بدون پول واقعی بگذرانید. فقط سیگنال‌ها را ببینید.")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(main())
