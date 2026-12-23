# -*- coding: utf-8 -*-
"""
مقایسه‌ی عملی صرافی‌ها با اعداد واقعی، نه حدس.

این ابزار از خود صرافی می‌پرسد و چیزهایی را می‌سنجد که واقعاً روی سود
شما اثر دارند:

  ۱. اسپرد (فاصله‌ی بهترین خرید و بهترین فروش) — این «کارمزد پنهان» است
     و در عمل مهم‌تر از کارمزد اعلامی است.
  ۲. کارمزد رفت‌وبرگشت مؤثر = اسپرد + کارمزد اعلامی دو طرف
  ۳. حداقل مبلغ سفارش — با سرمایه‌ی کم حیاتی است
  ۴. عمق بازار (حجم نزدیک قیمت) — اگر کم باشد، سفارش شما قیمت را جابه‌جا می‌کند
  ۵. تعداد کندل روزانه‌ی موجود — برای اینکه استراتژی قابل محاسبه باشد

اجرا:
    python -m tradebot.compare
    python -m tradebot.compare --exchanges wallex,nobitex --pair BTC
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.exchanges import build_exchange
from tradebot.httpnet import HttpClient, NetError, PermanentError

# نام نماد هر صرافی برای یک دارایی یکسان
PAIR_MAP = {
    "wallex": {"BTC": "BTCTMN", "ETH": "ETHTMN", "USDT": "USDTTMN"},
    "nobitex": {"BTC": "BTCIRT", "ETH": "ETHIRT", "USDT": "USDTIRT"},
    "binance": {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "USDT": "USDCUSDT"},
}


def spread_and_depth_wallex(pair: str, http: HttpClient) -> Optional[dict]:
    """اسپرد و عمق را از دفتر سفارش والکس می‌خواند."""
    try:
        d = http.get_json("https://api.wallex.ir/v1/depth", params={"symbol": pair})
        res = (d or {}).get("result") or {}
        bids = res.get("bid") or []
        asks = res.get("ask") or []
        if not bids or not asks:
            return None
        bid = float(bids[0]["price"])
        ask = float(asks[0]["price"])
        mid = (bid + ask) / 2
        # عمق: مجموع ارزش ۱۰ سطح اول هر طرف
        def notional(levels):
            total = 0.0
            for lv in levels[:10]:
                try:
                    total += float(lv["price"]) * float(lv["quantity"])
                except (KeyError, TypeError, ValueError):
                    pass
            return total
        return {
            "bid": bid, "ask": ask, "mid": mid,
            "spread_pct": (ask - bid) / mid * 100 if mid else None,
            "depth_bid": notional(bids), "depth_ask": notional(asks),
        }
    except (NetError, PermanentError, KeyError, TypeError, ValueError):
        return None


def spread_and_depth_nobitex(pair: str, http: HttpClient) -> Optional[dict]:
    try:
        d = http.get_json(f"https://api.nobitex.ir/v2/orderbook/{pair}")
        asks = d.get("asks") or []
        bids = d.get("bids") or []
        if not asks or not bids:
            return None
        ask = float(asks[0][0])
        bid = float(bids[0][0])
        mid = (bid + ask) / 2

        def notional(levels):
            total = 0.0
            for lv in levels[:10]:
                try:
                    total += float(lv[0]) * float(lv[1])
                except (IndexError, TypeError, ValueError):
                    pass
            return total
        return {
            "bid": bid, "ask": ask, "mid": mid,
            "spread_pct": (ask - bid) / mid * 100 if mid else None,
            "depth_bid": notional(bids), "depth_ask": notional(asks),
        }
    except (NetError, PermanentError, KeyError, TypeError, ValueError, IndexError):
        return None


SPREAD_FUNCS = {
    "wallex": spread_and_depth_wallex,
    "nobitex": spread_and_depth_nobitex,
}


def min_order_info(ex, exchange: str, pair: str) -> dict:
    """حداقل سفارش و دقت حجم را از خود صرافی می‌پرسد (اگر API بدهد)."""
    info = {}
    if exchange == "wallex" and hasattr(ex, "fee_hint"):
        h = ex.fee_hint(pair)
        if h:
            info["min_notional"] = h.get("minNotional")
            info["min_qty"] = h.get("minQty")
    return info


def analyse(exchange: str, asset: str, http: HttpClient) -> dict:
    out = {"exchange": exchange, "asset": asset, "ok": False, "notes": []}
    pair = PAIR_MAP.get(exchange, {}).get(asset)
    if not pair:
        out["notes"].append(f"نماد {asset} برای {exchange} تعریف نشده")
        return out
    out["pair"] = pair

    try:
        ex = build_exchange(exchange)
    except Exception as e:
        out["notes"].append(f"ساخت آداپتور ناموفق: {e}")
        return out
    out["name"] = ex.name

    # --- کندل ---
    try:
        candles = ex.daily_candles(pair, limit=400)
        out["candles"] = len(candles)
        out["last_close"] = candles[-1].close
        out["ok"] = True
    except Exception as e:
        out["notes"].append(f"کندل: {str(e)[:90]}")
        return out

    # --- اسپرد و عمق ---
    fn = SPREAD_FUNCS.get(exchange)
    if fn:
        sd = fn(pair, http)
        if sd:
            out.update(sd)
        else:
            out["notes"].append("دفتر سفارش خوانده نشد")

    # --- حداقل سفارش ---
    out.update(min_order_info(ex, exchange, pair))

    # --- نرخ دلار ---
    try:
        out["usd_irt"] = ex.usd_irt()
    except Exception:
        out["usd_irt"] = None

    return out


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="مقایسه‌ی عملی صرافی‌ها")
    ap.add_argument("--exchanges", default="wallex,nobitex",
                    help="فهرست صرافی‌ها با کاما")
    ap.add_argument("--asset", default="BTC", help="دارایی پایه: BTC یا ETH")
    ap.add_argument("--fee", type=float, default=0.7,
                    help="کارمزد اعلامی رفت‌وبرگشت شما به درصد (پیش‌فرض ۰.۷)")
    args = ap.parse_args(argv)

    names = [x.strip() for x in args.exchanges.split(",") if x.strip()]
    http = HttpClient(timeout=25)

    print("=" * 88)
    print(f"  مقایسه‌ی عملی صرافی‌ها — دارایی: {args.asset}")
    print("=" * 88)
    print("  نکته: همه‌ی اعداد از خود صرافی خوانده می‌شوند، نه از حافظه‌ی من.")
    print()

    results = [analyse(n, args.asset, http) for n in names]

    header = (f"  {'صرافی':<12}{'نماد':<10}{'کندل':>6}{'اسپرد٪':>10}"
              f"{'کارمزد مؤثر٪':>14}{'حداقل سفارش':>16}{'عمق خرید':>16}")
    print(header)
    print("  " + "-" * 84)

    best = None
    for r in results:
        if not r.get("ok"):
            print(f"  {r['exchange']:<12}{'—':<10}{'—':>6}{'دسترس نیست':>10}"
                  f"   {r['notes'][0][:50] if r['notes'] else ''}")
            continue
        spread = r.get("spread_pct")
        # کارمزد مؤثر = کارمزد اعلامی + هزینه‌ی غیرمستقیم اسپرد
        eff = (args.fee + (spread or 0)) if spread is not None else None
        mn = r.get("min_notional")
        mn_s = f"{mn:,.0f}" if mn else "نامعلوم"
        db = r.get("depth_bid")
        db_s = f"{db/1e6:,.0f}M" if db else "—"
        print(f"  {r['exchange']:<12}{r['pair']:<10}{r['candles']:>6}"
              f"{(f'{spread:.3f}' if spread is not None else '—'):>10}"
              f"{(f'{eff:.3f}' if eff is not None else '—'):>14}"
              f"{mn_s:>16}{db_s:>16}")
        if eff is not None and (best is None or eff < best[1]):
            best = (r["exchange"], eff, r)

    print()
    for r in results:
        if r.get("notes") and r.get("ok"):
            print(f"  ℹ️ {r['exchange']}: " + " | ".join(r["notes"]))

    # ---------------- تفسیر ----------------
    print()
    print("=" * 88)
    print("  این اعداد چه معنایی دارند؟")
    print("=" * 88)
    print("  • «اسپرد» همان کارمزد پنهان است: فاصله‌ی قیمت خرید و فروش.")
    print("    اگر اسپرد ۰.۵٪ باشد، همین لحظه‌ی ورود ۰.۵٪ در ضرر هستید.")
    print("  • «کارمزد مؤثر» = کارمزد اعلامی + اسپرد. این عددی است که واقعاً")
    print("    از سود شما کم می‌شود و باید در config.json بگذارید.")
    print("  • آزمون تاریخی نشان داد هر ۱٪ کارمزد اضافه، حدود ۳۰ واحد درصد")
    print("    از بازده ۷ ساله را می‌خورد. پس این عدد را دست‌کم نگیرید.")
    print("  • «حداقل سفارش» مهم است: اگر حداقل سفارش از حجم پیشنهادی ربات")
    print("    بزرگ‌تر باشد، نمی‌توانید آن معامله را ثبت کنید.")

    if best:
        name, eff, r = best
        print()
        print(f"  📌 بر اساس این اندازه‌گیری، «{name}» کم‌ترین هزینه‌ی مؤثر را دارد "
              f"({eff:.3f}٪).")
        print(f"     در config.json بگذارید:  \"exchange\": \"{name}\"")
        print(f"     و کارمزد مؤثر را دقیق وارد کنید:  \"fee_pct\": {eff:.2f}")
    print()
    print("  ⚠️ توجه: اسپرد در طول روز تغییر می‌کند و در بازار آرام کمتر است.")
    print("     برای تصمیم نهایی، این ابزار را چند بار در ساعات مختلف اجرا کنید.")
    print("=" * 88)
    return 0


if __name__ == "__main__":
    sys.exit(main())
