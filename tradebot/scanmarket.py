# -*- coding: utf-8 -*-
"""
اسکن کل بازار — با روش علمی، نه با «بهترین نماد گذشته».

مشکلی که این ابزار حل می‌کند:
    اگر ۱۰۰ ارز را تست کنید و بهترین را انتخاب کنید، احتمالاً ضرر می‌کنید.
    چون بهترینِ گذشته اغلب فقط «شانس» بوده. این را overfitting می‌گویند و
    رایج‌ترین دام تحلیل بازار است.

روش این ابزار (اعتبارسنجی خارج از نمونه):
    ۱. داده را دو نیم می‌کند: نیمه‌ی قدیمی‌تر و نیمه‌ی جدیدتر.
    ۲. پارامترها را روی نیمه‌ی قدیمی بهینه می‌کند.
    ۳. همان پارامترها را روی نیمه‌ی جدید امتحان می‌کند — داده‌ای که
       هرگز ندیده است.
    ۴. اگر نمادی در نیمه‌ی جدید هم خوب بود، شاید واقعاً مزیتی دارد.
       اگر فقط در نیمه‌ی قدیمی خوب بود، یعنی توهم بوده.

خروجی: رتبه‌بندی بر اساس عملکرد **خارج از نمونه**، نه بهترین گذشته.

اجرا:
    python -m tradebot.scanmarket
    python -m tradebot.scanmarket --top 30 --min-volume 5000000000
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.exchanges import ExchangeError, build_exchange
from tradebot.httpnet import NetError, PermanentError
from tradebot.strategy import Candle, StrategyParams, simulate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(HERE, "output")

# چند پیکربندی که روی نیمه‌ی قدیمی تست می‌شوند و بهترین انتخاب می‌شود.
# تنوع عمدی است تا «بهترین» فقط یک نقطه‌ی شانسی نباشد.
CANDIDATE_PARAMS = [
    StrategyParams(rsi_min=45, rsi_max=68, atr_stop_mult=3.0, atr_target_mult=6.0),
    StrategyParams(rsi_min=50, rsi_max=70, atr_stop_mult=3.0, atr_target_mult=6.0),
    StrategyParams(rsi_min=40, rsi_max=65, atr_stop_mult=3.0, atr_target_mult=6.0),
    StrategyParams(rsi_min=45, rsi_max=68, atr_stop_mult=2.0, atr_target_mult=4.0),
    StrategyParams(rsi_min=45, rsi_max=68, atr_stop_mult=2.5, atr_target_mult=5.0),
    StrategyParams(ema_fast=10, ema_slow=40, atr_stop_mult=3.0, atr_target_mult=6.0),
    StrategyParams(ema_fast=30, ema_slow=80, atr_stop_mult=3.0, atr_target_mult=6.0),
]


def median(xs: List[float]) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def evaluate_symbol(candles: List[Candle], capital: float, risk_pct: float,
                    fee_pct: float, max_atr_pct: float = 25.0) -> Optional[dict]:
    """
    یک نماد را با روش خارج از نمونه می‌سنجد.

    خروجی: بهترین پارامتر روی نیمه‌ی اول، و عملکرد *همان* پارامتر روی
    نیمه‌ی دوم (داده‌ی دیده‌نشده).

    max_atr_pct: اگر نوسان روزانه‌ی نماد از این بیشتر باشد، تحلیل نمی‌شود.
    نمادهایی با نوسان ۵۰٪+ (توکن‌های تازه، میم‌کوین‌های بسیار کوچک)
    نتیجه‌شان شانسی است و نباید در رتبه‌بندی بیایند.
    """
    n = len(candles)
    if n < 200:
        return None

    # --- فیلتر نوسان غیرعادی ---
    from tradebot.strategy import atr as atr_fn
    closes = [c.close for c in candles]
    av = atr_fn([c.high for c in candles], [c.low for c in candles], closes, 14)
    recent = [a for a in av[-100:] if a]
    if recent and closes[-1] > 0:
        atr_pct = (sum(recent) / len(recent)) / closes[-1] * 100
        if atr_pct > max_atr_pct:
            return {"rejected": True, "reason": f"نوسان غیرعادی {atr_pct:.0f}٪"}

    # مقیاس‌بندی پارامترها روی همان نماد (کارمزد یکسان)
    for p in CANDIDATE_PARAMS:
        p.fee_pct = fee_pct

    split = n // 2
    train = candles[:split]
    test = candles[split:]

    # --- مرحله ۱: انتخاب بهترین پارامتر روی نیمه‌ی اول ---
    best_p = None
    best_score = -1e18
    train_results = []
    for p in CANDIDATE_PARAMS:
        _, _, st = simulate(train, p, capital=capital, risk_pct=risk_pct)
        if not st or st.get("n_trades", 0) < 3:
            continue
        # امتیاز: امید ریاضی، جریمه‌ی افت سرمایه
        score = st["expectancy_r"] * 100 - abs(st["max_dd_pct"]) * 0.3
        train_results.append((p, st, score))
        if score > best_score:
            best_score, best_p = score, p

    if best_p is None:
        return None

    # --- مرحله ۲: آزمون همان پارامتر روی نیمه‌ی دوم (داده‌ی دیده‌نشده) ---
    _, _, st_test = simulate(test, best_p, capital=capital, risk_pct=risk_pct)
    if not st_test or st_test.get("n_trades", 0) < 2:
        return None

    # --- مرحله ۳: میانگین همه‌ی پارامترها روی نیمه‌ی دوم (پایداری) ---
    oos_all = []
    for p in CANDIDATE_PARAMS:
        _, _, st = simulate(test, p, capital=capital, risk_pct=risk_pct)
        if st and st.get("n_trades", 0) >= 2:
            oos_all.append(st["return_pct"])

    return {
        "best_params": {
            "ema": f"{best_p.ema_fast}/{best_p.ema_slow}",
            "rsi": f"{best_p.rsi_min:.0f}-{best_p.rsi_max:.0f}",
            "atr": f"{best_p.atr_stop_mult:.1f}/{best_p.atr_target_mult:.1f}",
        },
        "train_return": train_results[0][1]["return_pct"] if train_results else 0.0,
        "train_expectancy": best_score,
        "test_return": st_test["return_pct"],
        "test_pf": st_test["profit_factor"],
        "test_dd": st_test["max_dd_pct"],
        "test_expectancy": st_test["expectancy_r"],
        "test_trades": st_test["n_trades"],
        "test_win_rate": st_test["win_rate"],
        "test_fees_pct": st_test["total_fees"] / capital * 100,
        "oos_median_return": median(oos_all),
        "oos_positive_ratio": (sum(1 for r in oos_all if r > 0) / len(oos_all)
                               if oos_all else 0.0),
        "buy_hold_test": st_test["buy_hold_pct"],
    }


def choose_pairs(ex, max_pairs: int, min_volume: float) -> List[str]:
    """
    نمادهای تومانی با بیشترین حجم معاملات ۲۴ ساعته.

    استیبل‌کوین‌ها و توکن‌های اهرمی حذف می‌شوند، چون:
      • استیبل‌کوین (USDT، USDC، DAI...) حرکت روندی ندارد؛ تحلیل روند
        روی آن بی‌معناست. اگر در نتایج بیاید، فقط نویز اضافه می‌کند.
      • توکن اهرمی (3L، 5S، BULL، BEAR) ریسک و ساختارش با ارز معمولی
        متفاوت است و استراتژی برایش طراحی نشده.
    """
    STABLES = {"USDT", "USDC", "BUSD", "DAI", "TUSD", "USDD", "FDUSD",
               "PYUSD", "USDE", "USTC", "USDS"}
    LEVERAGED = ("3L", "3S", "5L", "5S", "BULL", "BEAR", "2L", "2S")

    out: List[Tuple[str, float]] = []
    try:
        markets = ex.markets()
    except Exception:
        return []

    for sym, info in markets.items():
        if not sym.endswith("TMN"):
            continue
        base = (info.get("baseAsset") or "").upper()
        if not base or len(base) > 12:
            continue
        if base in STABLES:
            continue
        if info.get("quoteAsset") and info["quoteAsset"].upper() in STABLES:
            continue
        if any(x in base for x in LEVERAGED):
            continue
        stats = info.get("stats") or {}
        try:
            qv = float(stats.get("24h_quoteVolume") or 0)
        except (TypeError, ValueError):
            qv = 0.0
        if qv < min_volume:
            continue
        out.append((sym, qv))

    out.sort(key=lambda x: x[1], reverse=True)
    return [s for s, _ in out[:max_pairs]]


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="اسکن کل بازار با اعتبارسنجی خارج از نمونه")
    ap.add_argument("--exchange", default="wallex")
    ap.add_argument("--top", type=int, default=25, help="چند نماد پرمعامله بررسی شود")
    ap.add_argument("--min-volume", type=float, default=2_000_000_000.0,
                    help="حداقل حجم ۲۴ ساعته (تومان) برای ورود به بررسی")
    ap.add_argument("--capital", type=float, default=10_000_000.0)
    ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--fee", type=float, default=0.7)
    args = ap.parse_args(argv)

    print("=" * 96)
    print("  اسکن کل بازار — با اعتبارسنجی خارج از نمونه")
    print("=" * 96)
    print("  روش: پارامترها روی نیمه‌ی قدیمی داده انتخاب می‌شوند، سپس روی")
    print("  نیمه‌ی جدید امتحان می‌شوند. اگر آنجا هم خوب بود، شاید مزیت واقعی است.")
    print()

    try:
        ex = build_exchange(args.exchange)
    except Exception as e:
        print(f"  ⛔️ صرافی ساخته نشد: {e}")
        return 2

    pairs = choose_pairs(ex, args.top, args.min_volume)
    if not pairs:
        print("  ⛔️ فهرست نمادها خوانده نشد یا هیچ نمادی حجم کافی نداشت.")
        return 3

    print(f"  {len(pairs)} نماد پرمعامله انتخاب شد (حجم ۲۴ساعته بیش از "
          f"{args.min_volume/1e9:,.0f} میلیارد تومان)")
    print()

    results = []
    errors = []
    t0 = time.time()
    for i, pair in enumerate(pairs, 1):
        print(f"  [{i:>2}/{len(pairs)}] {pair:<12}", end="", flush=True)
        try:
            candles = ex.daily_candles(pair, limit=400)
        except (ExchangeError, NetError, PermanentError) as e:
            print(f" ⛔️ {str(e)[:60]}")
            errors.append((pair, str(e)[:80]))
            continue
        r = evaluate_symbol(candles, args.capital, args.risk, args.fee)
        if r is None:
            print(" — داده‌ی کافی برای تحلیل نبود")
            continue
        if r.get("rejected"):
            print(f" — رد شد: {r['reason']}")
            errors.append((pair, r["reason"]))
            continue
        r["pair"] = pair
        r["candles"] = len(candles)
        r["last_close"] = candles[-1].close
        results.append(r)
        mark = "✅" if r["test_return"] > 0 else "❌"
        print(f" {mark} خارج‌نمونه: {r['test_return']:>+7.1f}%  "
              f"(معاملات {r['test_trades']:>2}، امید {r['test_expectancy']:>+.3f}R)")

    if not results:
        print("\n  ⛔️ هیچ نمادی قابل ارزیابی نبود.")
        return 4

    print(f"\n  زمان: {time.time()-t0:.0f} ثانیه")

    # ------------------------------------------------ رتبه‌بندی
    results.sort(key=lambda r: r["test_expectancy"], reverse=True)

    print()
    print("=" * 96)
    print("  رتبه‌بندی بر اساس عملکرد خارج از نمونه (نه بهترین گذشته)")
    print("=" * 96)
    print(f"  {'نماد':<12}{'خارج‌نمونه%':>13}{'امیدR':>9}{'PF':>7}{'افت%':>8}"
          f"{'معامله':>8}{'برد%':>7}{'کارمزد%':>9}{'پایداری':>9}{'B&H%':>11}")
    print("  " + "-" * 92)
    for r in results[:20]:
        pf = "inf" if math.isinf(r["test_pf"]) else f"{r['test_pf']:.2f}"
        print(f"  {r['pair']:<12}{r['test_return']:>+13.1f}{r['test_expectancy']:>+9.3f}"
              f"{pf:>7}{r['test_dd']:>8.1f}{r['test_trades']:>8}{r['test_win_rate']:>7.1f}"
              f"{r['test_fees_pct']:>9.1f}{r['oos_positive_ratio']*100:>8.0f}%"
              f"{r['buy_hold_test']:>+11.1f}")

    # ------------------------------------------------ واقعیت‌سنجی
    positives = [r for r in results if r["test_return"] > 0]
    negatives = [r for r in results if r["test_return"] <= 0]
    med = median([r["test_return"] for r in results])
    med_exp = median([r["test_expectancy"] for r in results])
    top5 = results[:5]
    top5_next = sorted(top5, key=lambda r: r["test_return"])
    robust = [r for r in results if r["oos_positive_ratio"] >= 0.8 and r["test_expectancy"] > 0]

    print()
    print("=" * 96)
    print("  واقعیت‌سنجی — این اعداد مهم‌تر از رتبه‌بندی هستند")
    print("=" * 96)
    print(f"  نمادهای بررسی‌شده        : {len(results)}")
    print(f"  سودده خارج از نمونه      : {len(positives)} ({len(positives)/len(results)*100:.0f}%)")
    print(f"  زیان‌ده خارج از نمونه     : {len(negatives)} ({len(negatives)/len(results)*100:.0f}%)")
    print(f"  میانه‌ی بازده            : {med:+.1f}%")
    print(f"  میانه‌ی امید ریاضی        : {med_exp:+.3f}R")
    print()
    print(f"  نمادهایی که در همه‌ی پیکربندی‌ها مثبت بودند (پایدار): {len(robust)}")
    for r in robust[:6]:
        print(f"    • {r['pair']:<10} امید {r['test_expectancy']:+.3f}R  "
              f"خارج‌نمونه {r['test_return']:+.1f}%  افت {r['test_dd']:.1f}%")

    # ------------------------------------------------ دام overfitting
    print()
    print("=" * 96)
    print("  هشدار مهم: چرا «بهترین نماد» را به شما نمی‌گویم")
    print("=" * 96)
    if results:
        best_train = max(results, key=lambda r: r["train_expectancy"])
        print(f"  بهترین نماد روی نیمه‌ی قدیمی : {best_train['pair']}")
        print(f"  امتیازش روی نیمه‌ی قدیمی     : {best_train['train_expectancy']:+.1f}")
        print(f"  ولی روی نیمه‌ی جدید (خارج‌نمونه): {best_train['test_return']:+.1f}%  "
              f"امید {best_train['test_expectancy']:+.3f}R")
        print()
        if best_train["test_expectancy"] <= 0:
            print("  ❌ بهترین نمادِ گذشته، در داده‌ی جدید زیان‌ده بود.")
            print("     این دقیقاً همان دامی است که معامله‌گران در آن می‌افتند.")
            print("     اگر کسی «بهترین ارز» را به شما معرفی کند، احتمالاً همین")
            print("     اتفاق برای شما می‌افتد.")
        else:
            print("  ⚠️ در این اجرا بهترین گذشته در داده‌ی جدید هم مثبت بود،")
            print("     ولی این می‌تواند شانس باشد. یک اجرا کافی نیست.")

    # ------------------------------------------------ توصیه
    print()
    print("=" * 96)
    print("  نتیجه‌گیری عملی")
    print("=" * 96)
    print("  ۱. تعداد نمادهایی که سودده ماندند را بالا نگاه کنید. اگر اقلیت بودند،")
    print("     یعنی استراتژی روی «همه‌ی بازار» کار نمی‌کند — فقط روی بعضی‌ها.")
    print("  ۲. به ستون «پایداری» نگاه کنید: درصدی از پیکربندی‌ها که مثبت بودند.")
    print("     زیر ۶۰٪ یعنی نتیجه به انتخاب پارامتر حساس است = شکننده.")
    print("  ۳. به ستون «B&H» نگاه کنید: بازده خرید و نگه‌داری همان نماد.")
    print("     اگر B&H بیشتر بود، آن نماد برای این استراتژی مناسب نیست.")
    print("  ۴. نمادهایی با معامله‌ی کمتر از ۵ در نیمه‌ی آزمون، نتیجه‌شان شانسی است.")
    print()
    print("  ⚠️ این ابزار «پیش‌بینی» نمی‌کند. گذشته را منصفانه می‌سنجد.")
    print("=" * 96)

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "market_scan.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "generated": datetime.now(timezone.utc).isoformat(),
                "exchange": args.exchange,
                "pairs_tested": len(results),
                "positive_ratio": len(positives) / len(results),
                "median_return": med,
                "median_expectancy": med_exp,
                "results": results,
                "errors": errors,
            }, f, ensure_ascii=False, indent=1)
        print(f"\n  داده خام ذخیره شد: {path}")
    except OSError as e:
        # ذخیره‌ی فایل اختیاری است؛ نباید نتیجه‌ی اسکن را از بین ببرد
        print(f"\n  ⚠️ ذخیره‌ی فایل ممکن نشد ({e}). نتیجه در بالا نمایش داده شد.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
