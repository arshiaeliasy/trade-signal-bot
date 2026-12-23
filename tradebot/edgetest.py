# -*- coding: utf-8 -*-
"""
آزمون لبه‌ها و مقاومت در برابر داده‌ی خراب.

اینجا دنبال باگ می‌گردیم، نه تأیید گرفتن. هر تستی که بشکند یعنی یک مسیر
واقعی وجود دارد که ربات در آن یا کرش می‌کند یا عدد غلط می‌دهد.

اجرا: python -m tradebot.edgetest
"""

from __future__ import annotations

import math
import os
import random
import sys
import traceback
from datetime import datetime, timezone
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.money import Quote, split_pair
from tradebot.signal_format import (buy_message, esc, fa, fa_float, price,
                                    pct, qty_str, summary_message, wait_message)
from tradebot.strategy import (Candle, StrategyParams, analyse, atr, ema, rsi,
                               simulate, size_position)

PASS, FAIL, CRASH = [], [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


def expect_no_crash(name: str, fn) -> Optional[object]:
    """اجرای یک قطعه کد که نباید کرش کند."""
    try:
        r = fn()
        check(name, True)
        return r
    except Exception as e:
        CRASH.append(f"{name}: {type(e).__name__}: {e}")
        print(f"  💥 {name} -> {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)
        return None


def make_candles(closes: List[float], start_ts: int = 1_600_000_000_000) -> List[Candle]:
    out = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else c
        h = max(o, c) * 1.005
        l = min(o, c) * 0.995
        out.append(Candle(start_ts + i * 86_400_000, o, h, l, c, 1.0))
    return out


def uptrend(n: int, start: float = 100.0, step: float = 1.01, jitter: float = 0.0,
            seed: int = 1) -> List[float]:
    rnd = random.Random(seed)
    out, p = [], start
    for _ in range(n):
        p *= step * (1 + rnd.gauss(0, jitter))
        out.append(p)
    return out


# ============================================================================


def t_indicators():
    print("\n[۱] اندیکاتورها روی ورودی‌های لبه‌ای")
    check("EMA با دوره‌ی صفر کرش نمی‌کند", ema([1, 2, 3], 0) == [None, None, None])
    check("EMA با داده‌ی کمتر از دوره", ema([1, 2], 5) == [None, None])
    check("EMA روی لیست خالی", ema([], 3) == [])
    check("RSI روی لیست کوتاه", rsi([1, 2, 3], 14) == [None, None, None])
    check("RSI با قیمت ثابت (تقسیم بر صفر)",
          all(v is None or v == 100.0 for v in rsi([5.0] * 30, 14)),
          str(rsi([5.0] * 30, 14)[-1]))
    check("ATR روی لیست کوتاه", atr([1], [1], [1], 14) == [None])
    check("ATR با دامنه‌ی صفر",
          all(v is None or v == 0.0 for v in atr([5.0] * 30, [5.0] * 30, [5.0] * 30, 14)))

    # مقایسه با مقدار مرجع RSI (سری صعودی یکنواخت باید ۱۰۰ بدهد)
    r = rsi(list(range(1, 60)), 14)
    check("RSI سری صعودی یکنواخت = ۱۰۰", abs(r[-1] - 100.0) < 1e-9, str(r[-1]))


def t_analyse_edges():
    print("\n[۲] analyse روی داده‌های مرزی")
    p = StrategyParams()

    check("داده‌ی خیلی کم -> None", analyse(make_candles([100.0] * 10), p) is None)

    flat = make_candles([100.0] * 120)
    r = expect_no_crash("قیمت کاملاً ثابت کرش نمی‌کند (ATR=0)", lambda: analyse(flat, p))
    check("قیمت ثابت -> هیچ سیگنالی تولید نمی‌شود", r is None or r.action != "BUY",
          getattr(r, "action", "None"))

    # سری نزولی: هرگز نباید BUY بدهد
    down = make_candles(uptrend(150, 1000, 0.99, 0.004, seed=3))
    r = expect_no_crash("سری نزولی تحلیل می‌شود", lambda: analyse(down, p))
    check("سری نزولی هرگز سیگنال خرید نمی‌دهد", r is None or r.action != "BUY",
          getattr(r, "action", "None"))

    # سری صعودی یکنواخت: ممکن است RSI اشباع شود -> باید یا BUY یا WAIT باشد، نه کرش
    up = make_candles(uptrend(150, 100, 1.02, 0.0, seed=5))
    r = expect_no_crash("سری صعودی تحلیل می‌شود", lambda: analyse(up, p))
    if r:
        check("سیگنال صعودی یک وضعیت معتبر دارد", r.action in ("BUY", "WAIT", "EXIT"), r.action)
        check("حد ضرر زیر قیمت ورود است", r.stop < r.entry, f"{r.stop} >= {r.entry}")
        check("حد سود بالای قیمت ورود است", r.target > r.entry)
        check("R:R مثبت و محدود است", 0 < r.rr < 100, str(r.rr))
        check("اطمینان بین ۰ و ۱۰۰", 0 <= r.confidence <= 100, str(r.confidence))
        if r.action == "BUY":
            check("سیگنال BUY هیچ مانعی ندارد", len(r.blockers) == 0, str(r.blockers))

    # قیمت‌های بسیار کوچک و بسیار بزرگ
    for label, base in (("بسیار کوچک", 0.00000012), ("بسیار بزرگ", 9_000_000.0)):
        cs = make_candles(uptrend(150, base, 1.01, 0.01, seed=7))
        rr = expect_no_crash(f"قیمت {label} تحلیل می‌شود", lambda cs=cs: analyse(cs, p))
        if rr:
            check(f"قیمت {label}: اعداد متناهی‌اند",
                  all(math.isfinite(x) for x in (rr.entry, rr.stop, rr.target, rr.atr)))
            check(f"قیمت {label}: ATR٪ معقول است", 0 <= rr.atr_pct < 500, str(rr.atr_pct))


def t_sizing():
    print("\n[۳] اندازه‌گذاری پوزیشن روی حالت‌های مرزی")
    p = StrategyParams()
    up = make_candles(uptrend(150, 100, 1.012, 0.004, seed=11))
    plan = analyse(up, p, "TESTPAIR")
    if plan is None or plan.action != "BUY":
        print("  (هیچ سیگنال BUY تولید نشد؛ بخش اندازه‌گذاری با پلن مصنوعی تست می‌شود)")
        plan = analyse(up, p, "TESTPAIR")
        if plan is None:
            check("تولید پلن برای تست اندازه‌گذاری", False, "پلن ساخته نشد")
            return
        plan.action = "BUY"

    cap = 10_000_000.0
    for risk in (0.1, 1.0, 2.0, 5.0, 10.0):
        pl = size_position(plan, cap, risk)
        want = cap * risk / 100
        got = pl.qty * abs(pl.entry - pl.stop)
        ok = abs(got - pl.risk_amount) < max(1.0, pl.risk_amount * 0.001)
        check(f"ریسک {risk}٪ -> risk_amount با حجم هم‌خوان است", ok,
              f"qty*stop_dist={got:.2f} risk_amount={pl.risk_amount:.2f}")
        check(f"ریسک {risk}٪ -> زیان بیش از سرمایه نیست", pl.risk_amount <= cap * 1.0001)
        check(f"ریسک {risk}٪ -> ارزش پوزیشن بیش از سرمایه نیست",
              pl.notional <= cap * 1.0001, f"{pl.notional:.0f} > {cap:.0f}")
        if pl.risk_amount < want:
            # فقط وقتی سقف سرمایه فعال شده باشد مجاز است
            check(f"ریسک {risk}٪ -> کاهش فقط به‌خاطر سقف سرمایه",
                  abs(pl.notional - cap) < cap * 0.001, "کاهش بی‌دلیل")

    # سرمایه‌های نامعتبر
    for bad_cap in (0.0, -100.0):
        pl = expect_no_crash(f"سرمایه‌ی {bad_cap} کرش نمی‌کند",
                             lambda bc=bad_cap: size_position(plan, bc, 2.0))
        if pl:
            check(f"سرمایه‌ی {bad_cap} -> حجم صفر یا نامنفی",
                  pl.qty >= 0 and math.isfinite(pl.qty), str(pl.qty))

    # حد ضرر برابر قیمت ورود (فاصله صفر)
    zero = analyse(up, p, "Z")
    if zero:
        zero.stop = zero.entry
        pl = expect_no_crash("فاصله‌ی حد ضرر صفر کرش نمی‌کند",
                             lambda: size_position(zero, cap, 2.0))
        if pl:
            check("فاصله‌ی صفر -> حجم صفر (تقسیم بر صفر مدیریت شد)", pl.qty == 0.0, str(pl.qty))


def t_simulate_edges():
    print("\n[۴] شبیه‌ساز روی داده‌های مرزی")
    p = StrategyParams()

    check("داده‌ی خیلی کم -> نتیجه‌ی خالی",
          simulate(make_candles([100.0] * 20), p)[2] == {})

    flat = make_candles([100.0] * 400)
    r = expect_no_crash("شبیه‌ساز با قیمت ثابت کرش نمی‌کند",
                        lambda: simulate(flat, p, 1_000_000, 2.0))
    if r and r[2]:
        check("قیمت ثابت -> صفر معامله", r[2]["n_trades"] == 0, str(r[2]["n_trades"]))
        check("قیمت ثابت -> بازده صفر", abs(r[2]["return_pct"]) < 1e-6, str(r[2]["return_pct"]))

    down = make_candles(uptrend(500, 1000, 0.995, 0.005, seed=13))
    r = expect_no_crash("شبیه‌ساز روی روند نزولی", lambda: simulate(down, p, 1_000_000, 2.0))
    if r and r[2]:
        check("روند نزولی -> هیچ معامله‌ای", r[2]["n_trades"] == 0, str(r[2]["n_trades"]))

    up = make_candles(uptrend(600, 100, 1.008, 0.02, seed=17))
    r = expect_no_crash("شبیه‌ساز روی روند صعودی", lambda: simulate(up, p, 10_000_000, 2.0))
    if r and r[2]:
        st, trades = r[2], r[1]
        check("معامله تولید شد", st["n_trades"] > 0, str(st["n_trades"]))
        check("موجودی نهایی متناهی است", math.isfinite(st["final_equity"]), str(st["final_equity"]))
        check("افت سرمایه بین ۰ و ۱۰۰ است", -100.0 <= st["max_dd_pct"] <= 0.0,
              str(st["max_dd_pct"]))
        check("نرخ برد بین ۰ و ۱۰۰", 0 <= st["win_rate"] <= 100, str(st["win_rate"]))
        check("R هر معامله متناهی است", all(math.isfinite(t.r) for t in trades))
        check("موجودی هرگز منفی نشد",
              all(v >= 0 for _, v in r[0]), f"min={min(v for _, v in r[0]):.2f}")
        # تناقض حسابداری: مجموع سود/زیان معاملات = تغییر موجودی
        total = sum(t.pnl for t in trades)
        drift = abs((st["final_equity"] - 10_000_000) - total)
        check("حسابداری سازگار است (مجموع PnL = تغییر موجودی)",
              drift < max(1.0, abs(total) * 0.01), f"اختلاف={drift:.2f}")


def t_money_edges():
    print("\n[۵] واحد پول و قالب‌بندی روی ورودی‌های عجیب")
    check("split_pair روی رشته‌ی خالی", split_pair("") == ("", ""))
    check("split_pair بدون ارز مظنه", split_pair("BTC") == ("BTC", ""))
    check("split_pair با خط تیره", split_pair("BTC-IRT") == ("BTC", "IRT"))
    check("split_pair با اسلش", split_pair("eth/usdt") == ("ETH", "USDT"))

    q_none = Quote("BTCIRT", None)
    check("Quote بدون نرخ دلار: واحد تومان می‌ماند", q_none.unit == "toman")
    check("Quote بدون نرخ دلار: تبدیل ناممکن -> None", q_none.alt_value(1000) is None)
    check("Quote با نرخ صفر", Quote("BTCIRT", 0.0).usd_irt is None)
    check("Quote با نرخ منفی", Quote("BTCIRT", -5.0).usd_irt is None)

    for bad in (None, 0, -1, float("inf")):
        r = expect_no_crash(f"نمایش عدد {bad} کرش نمی‌کند", lambda b=bad: (fa(b), price(b), pct(b), qty_str(b)))
        if r:
            check(f"نمایش عدد {bad} متن معتبر می‌دهد",
                  all(isinstance(x, str) and x for x in r), str(r))

    check("esc کاراکترهای HTML را بی‌خطر می‌کند",
          esc("<b>x</b> & y") == "&lt;b&gt;x&lt;/b&gt; &amp; y")
    check("esc روی None", esc(None) == "")

    q = Quote("BTCIRT", 100_000.0)
    for cap in (1.0, 8_000_000.0):
        cs = make_candles(uptrend(150, 5000, 1.011, 0.004, seed=23))
        plan = analyse(cs, StrategyParams(), "BTCIRT")
        if plan and plan.action == "BUY":
            size_position(plan, cap, 2.0)
            plan.base = "BTC"
            txt = buy_message(plan, cap, q)
            check(f"متن با سرمایه‌ی {cap:.0f} بدون NaN/inf است",
                  "nan" not in txt.lower() and "inf" not in txt.lower())
            check(f"متن با سرمایه‌ی {cap:.0f} تگ‌های متوازن دارد",
                  txt.count("<b>") == txt.count("</b>") and txt.count("<code>") == txt.count("</code>"))
            break


def t_fuzz():
    print("\n[۶] آزمون تصادفی (fuzz) — ۳۰۰ سری قیمت تصادفی")
    p = StrategyParams()
    rnd = random.Random(20261212)
    crashes, bad_values, buys = 0, 0, 0

    for trial in range(300):
        n = rnd.randint(60, 250)
        mode = rnd.choice(["walk", "trend", "spike", "flat"])
        price = rnd.uniform(0.001, 50_000)
        closes = []
        for i in range(n):
            if mode == "walk":
                price *= 1 + rnd.gauss(0, 0.03)
            elif mode == "trend":
                price *= 1 + rnd.gauss(0.004, 0.015)
            elif mode == "spike":
                price *= 1 + rnd.gauss(0, 0.08)
            else:
                price *= 1 + rnd.gauss(0, 0.0005)
            price = max(price, 1e-9)
            closes.append(price)

        cs = make_candles(closes)
        try:
            plan = analyse(cs, p, "FUZZ")
            if plan:
                vals = [plan.entry, plan.stop, plan.target, plan.atr, plan.rr,
                        plan.confidence, plan.atr_pct]
                if not all(math.isfinite(v) for v in vals):
                    bad_values += 1
                if plan.action == "BUY":
                    buys += 1
                    if not (plan.stop < plan.entry < plan.target):
                        bad_values += 1
                    pl = size_position(plan, 10_000_000.0, 2.0)
                    if not (math.isfinite(pl.qty) and pl.qty >= 0):
                        bad_values += 1
                    if pl.risk_amount > 10_000_000.0 * 1.001:
                        bad_values += 1
            simulate(cs, p, 10_000_000.0, 2.0)
        except Exception as e:
            crashes += 1
            if crashes <= 3:
                print(f"    💥 trial {trial} mode={mode}: {type(e).__name__}: {e}")

    check("۳۰۰ سری تصادفی بدون کرش", crashes == 0, f"crashes={crashes}")
    check("۳۰۰ سری تصادفی بدون مقدار نامعتبر", bad_values == 0, f"bad={bad_values}")
    print(f"  ℹ️ در این ۳۰۰ سری، {buys} سیگنال خرید معتبر تولید شد (فیلترها سخت‌گیرند)")


def t_quote_roundtrip():
    print("\n[۷] رفت‌وبرگشت تبدیل واحد پول")
    rate = 100_000.0
    q_rial = Quote("BTCIRT", rate)
    check("پلن تومانی: تبدیل هویت است", q_rial.to_display(5_000_000) == 5_000_000)
    check("پلن تومانی: معادل دلاری درست",
          abs(q_rial.alt_value(5_000_000) - 50) < 1e-9, str(q_rial.alt_value(5_000_000)))

    q_usd = Quote("BTCUSDT", rate)
    check("پلن دلاری: تبدیل به تومان", q_usd.to_display(50) == 5_000_000)
    check("پلن دلاری: المعادل دلاری خودش", abs(q_usd.alt_value(5_000_000) - 50) < 1e-9)

    q_usd_nofx = Quote("BTCUSDT", None)
    check("بدون نرخ: پلن دلاری به دلار می‌ماند", q_usd_nofx.to_display(50) == 50)
    check("بدون نرخ: واحد دلار", q_usd_nofx.unit == "usd")
    check("بدون نرخ: معادل دوم وجود ندارد", q_usd_nofx.alt_value(50) is None)


# ============================================================================


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون لبه‌ها و مقاومت — جست‌وجوی باگ")
    print("=" * 78)
    for fn in (t_indicators, t_analyse_edges, t_sizing, t_simulate_edges,
               t_money_edges, t_fuzz, t_quote_roundtrip):
        fn()

    print("\n" + "=" * 78)
    total = len(PASS) + len(FAIL)
    print(f"  نتیجه: {len(PASS)}/{total} موفق   |   {len(FAIL)} ناموفق   |   {len(CRASH)} کرش")
    if FAIL:
        print("\n  ❌ تست‌های ناموفق (این‌ها باگ‌اند):")
        for f in FAIL:
            print(f"     • {f}")
    if CRASH:
        print("\n  💥 کرش‌ها:")
        for c in CRASH:
            print(f"     • {c}")
    print("=" * 78)
    return 1 if (FAIL or CRASH) else 0


if __name__ == "__main__":
    sys.exit(main())
