# -*- coding: utf-8 -*-
"""
ابزار کاوش صرافی — روی سیستم خودتان اجرا کنید.

چرا لازم است؟ آدرس و ساختار API صرافی‌های ایرانی گاهی تغییر می‌کند و
بعضی از آن‌ها فقط از داخل ایران در دسترس‌اند. این ابزار:
  ۱. می‌گوید کدام صرافی از سیستم شما در دسترس است
  ۲. برای هر صرافی، کندل روزانه و آخرین قیمت را واقعاً می‌گیرد
  ۳. اگر چیزی کار نکرد، دقیقاً می‌گوید کجا شکست خورد

اجرا:
    python -m tradebot.discover
    python -m tradebot.discover --pair BTCTMN
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import traceback
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.exchanges import EXCHANGES, ExchangeError, build_exchange
from tradebot.httpnet import NetError, PermanentError

# نمادهای محتمل برای هر صرافی (نام‌گذاری‌ها متفاوت است)
PAIR_HINTS = {
    "nobitex": ["BTCIRT", "ETHIRT", "BTCUSDT"],
    "wallex": ["BTCTMN", "ETHTMN", "BTCUSDT"],
    "binance": ["BTCUSDT", "ETHUSDT"],
    "mock": ["BTCIRT", "ETHIRT"],
}


def hr(title: str = "") -> None:
    print("\n" + "=" * 78)
    if title:
        print(f"  {title}")
        print("=" * 78)


def dns_ok(host: str) -> tuple:
    try:
        ip = socket.gethostbyname(host)
        return True, ip
    except Exception as e:
        return False, str(e)


def check_exchange(name: str) -> dict:
    """یک صرافی را کامل می‌سنجد."""
    result = {"name": name, "dns": None, "candles": 0, "price": None, "errors": []}
    host_map = {
        "nobitex": "api.nobitex.ir",
        "wallex": "api.wallex.ir",
        "binance": "data-api.binance.vision",
        "mock": None,
    }
    host = host_map.get(name)
    if host:
        ok, info = dns_ok(host)
        result["dns"] = ok
        print(f"  DNS {host:26} : {'✅ ' + info if ok else '⛔️ ' + info}")
        if not ok:
            result["errors"].append(
                f"دامنه‌ی {host} حل نشد. یا فیلتر است، یا DNS شما مشکل دارد."
            )
            return result

    try:
        ex = build_exchange(name)
    except Exception as e:
        result["errors"].append(f"ساخت آداپتور: {e}")
        print(f"  ساخت آداپتور : ⛔️ {e}")
        return result

    print(f"  نام صرافی     : {ex.name}")

    # --- نرخ دلار ---
    try:
        rate = ex.usd_irt()
        if rate:
            print(f"  نرخ تتر/تومان : ✅ {rate:,.0f}")
        else:
            print("  نرخ تتر/تومان : ⚠️ دریافت نشد (از نرخ دستی استفاده می‌شود)")
    except Exception as e:
        print(f"  نرخ تتر/تومان : ⚠️ {type(e).__name__}: {str(e)[:80]}")

    # --- کندل و قیمت برای هر نماد محتمل ---
    for pair in PAIR_HINTS.get(name, ["BTCIRT"]):
        try:
            candles = ex.daily_candles(pair, limit=400)
            first = datetime.fromtimestamp(candles[0].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
            last = datetime.fromtimestamp(candles[-1].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
            print(f"  {pair:10}: ✅ {len(candles):>4} کندل روزانه  ({first} تا {last})  "
                  f"آخرین بسته: {candles[-1].close:,.4f}")
            result["candles"] = max(result["candles"], len(candles))
            try:
                t = ex.ticker(pair)
                if t:
                    print(f"  {'':10}  قیمت لحظه‌ای: {t:,.4f}")
                    result["price"] = t
            except Exception as e:
                print(f"  {'':10}  قیمت لحظه‌ای: ⚠️ {str(e)[:70]}")
        except ExchangeError as e:
            msg = str(e)[:150]
            result["errors"].append(f"{pair}: {msg}")
            print(f"  {pair:10}: ⛔️ {msg}")
        except (NetError, PermanentError) as e:
            result["errors"].append(f"{pair}: خطای شبکه {e}")
            print(f"  {pair:10}: ⛔️ خطای شبکه: {str(e)[:120]}")
        except Exception as e:
            result["errors"].append(f"{pair}: {type(e).__name__} {e}")
            print(f"  {pair:10}: 💥 {type(e).__name__}: {str(e)[:120]}")

    return result


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="کاوش صرافی‌ها و بررسی دسترسی")
    ap.add_argument("--only", help="فقط یک صرافی (nobitex، wallex، ...)")
    ap.add_argument("--pair", help="نماد خاص برای تست (روی حدس‌های پیش‌فرض اولویت دارد)")
    args = ap.parse_args(argv)

    names = [args.only] if args.only else ["nobitex", "wallex", "binance"]
    results = []

    print("=" * 78)
    print("  کاوش صرافی‌ها — کدام از سیستم شما در دسترس است؟")
    print("=" * 78)

    for name in names:
        if name not in EXCHANGES:
            print(f"\n  ⚠️ صرافی «{name}» پشتیبانی نمی‌شود. گزینه‌ها: {', '.join(EXCHANGES)}")
            continue
        if args.pair:
            PAIR_HINTS[name] = [args.pair.upper()]
        hr(f"صرافی: {name}")
        results.append(check_exchange(name))

    hr("خلاصه")
    usable = []
    for r in results:
        ok = r["candles"] >= 60
        if ok:
            usable.append(r["name"])
        mark = "✅" if ok else "⛔️"
        note = f"{r['candles']} کندل" if ok else (r["errors"][0][:70] if r["errors"] else "داده نیامد")
        print(f"  {mark} {r['name']:<10} {note}")

    print()
    if usable:
        print(f"  صرافی‌های قابل استفاده از سیستم شما: {', '.join(usable)}")
        print(f"\n  برای انتخاب یکی، در config.json بنویسید:")
        print(f'     "exchange": "{usable[0]}"')
        print(f'     "pairs": [{", ".join(repr(p) for p in PAIR_HINTS.get(usable[0], []))}]')
    else:
        print("  ⛔️ هیچ صرافی‌ای از سیستم شما در دسترس نبود.")
        print("     اگر در ایران هستید، معمولاً باید بدون فیلترشکن اجرا کنید؛")
        print("     صرافی‌های ایرانی ترافیک خارج را مسدود می‌کنند.")
    print("=" * 78)
    return 0 if usable else 1


if __name__ == "__main__":
    sys.exit(main())
