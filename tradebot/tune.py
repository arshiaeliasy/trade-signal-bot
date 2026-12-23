# -*- coding: utf-8 -*-
"""
جست‌وجوی پارامترها و تحلیل حساسیت به کارمزد.

هدف: پیدا کردن پیکربندی‌ای که روی «همه‌ی» نمادها قابل قبول باشد،
نه فقط بهترین عدد روی یک نماد (که معمولاً برازش روی گذشته است).

اجرا: python -m tradebot.tune
"""

from __future__ import annotations

import itertools
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.selfcheck import fetch_daily
from tradebot.strategy import StrategyParams, simulate

SYMS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "ETHUSDT"]
SYMS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"]
CAP = 10_000_000.0


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else 0.0


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    data = {s: fetch_daily(s) for s in SYMS}
    print(f"نمادها: {', '.join(SYMS)}  |  کندل روزانه تا ۲۰۲۶-۱۲-۱۲\n")

    grid = {
        "rsi": [(45, 68), (45, 60), (40, 65), (50, 70), (35, 60)],
        "stop_target": [(2.0, 3.0), (1.5, 3.0), (2.0, 4.0), (3.0, 6.0), (2.0, 2.0)],
        "risk": [1.0, 2.0, 5.0],
        "min_atr": [0.0, 3.0, 5.0],
    }

    results = []
    total = (len(grid["rsi"]) * len(grid["stop_target"])
             * len(grid["risk"]) * len(grid["min_atr"]))
    done = 0
    for (rmin, rmax), (sm, tm), risk, matr in itertools.product(
        grid["rsi"], grid["stop_target"], grid["risk"], grid["min_atr"]
    ):
        done += 1
        print(f"  {done}/{total} ...", end="\r")
        p = StrategyParams(
            rsi_min=rmin, rsi_max=rmax,
            atr_stop_mult=sm, atr_target_mult=tm,
            min_atr_pct=matr, max_hold_days=20,
        )
        rets, pfs, dds, exps, ntr = [], [], [], [], []
        fee_pct_total = []
        for s in SYMS:
            _, trades, st = simulate(data[s], p, capital=CAP, risk_pct=risk, symbol=s)
            if not st:
                continue
            rets.append(st["return_pct"])
            pfs.append(st["profit_factor"])
            dds.append(st["max_dd_pct"])
            exps.append(st["expectancy_r"])
            ntr.append(st["n_trades"])
            fee_pct_total.append(st["total_fees"] / CAP * 100)
        if not rets:
            continue
        results.append({
            "rsi": f"{rmin}-{rmax}", "stop": sm, "target": tm, "risk": risk, "min_atr": matr,
            "med_ret": median(rets), "min_ret": min(rets), "max_ret": max(rets),
            "med_pf": median(pfs), "med_dd": median(dds), "med_exp": median(exps),
            "med_trades": median(ntr), "med_fees_pct": median(fee_pct_total),
        })
    print(" " * 40, end="\r")

    results.sort(key=lambda r: r["med_ret"], reverse=True)
    print("=" * 118)
    print("  بهترین ۱۵ پیکربندی بر اساس میانه‌ی بازده بین ۴ نماد (ریسک هر معامله متغیر)")
    print("=" * 118)
    print(f"{'RSI':>8}{'stop':>6}{'target':>7}{'risk%':>7}{'minATR':>8}"
          f"{'میانه%':>9}{'بدترین%':>9}{'میانهPF':>9}{'میانهDD%':>10}"
          f"{'میانهR':>9}{'معامله':>8}{'کارمزد%':>9}")
    print("-" * 118)
    for r in results[:15]:
        pf = "inf" if math.isinf(r["med_pf"]) else f"{r['med_pf']:.2f}"
        print(f"{r['rsi']:>8}{r['stop']:>6.1f}{r['target']:>7.1f}{r['risk']:>7.1f}"
              f"{r['min_atr']:>8.1f}{r['med_ret']:>+9.1f}{r['min_ret']:>+9.1f}"
              f"{pf:>9}{r['med_dd']:>10.1f}{r['med_exp']:>+9.3f}"
              f"{r['med_trades']:>8.0f}{r['med_fees_pct']:>9.1f}")

    # ---------------- پایداری: میانه به تفکیک هر پارامتر ----------------
    print("\n" + "=" * 118)
    print("  پایداری: میانه‌ی بازده وقتی یک پارامتر تغییر می‌کند (عدد بزرگ‌تر = پایدارتر)")
    print("=" * 118)
    for key, label in (("risk", "ریسک هر معامله (%)"), ("min_atr", "حداقل نوسان (%)"),
                       ("stop", "ضریب حد ضرر ATR"), ("rsi", "بازه RSI")):
        vals = {}
        for r in results:
            vals.setdefault(r[key], []).append(r["med_ret"])
        print(f"\n  {label}:")
        for k in sorted(vals, key=lambda x: (isinstance(x, str), x)):
            v = vals[k]
            print(f"    {str(k):>10} : میانه {median(v):+7.1f}٪   (تعداد ترکیب: {len(v)})")

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output", "tuning.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print(f"\nذخیره شد: {out}")

    # ---------------- حساسیت به کارمزد روی بهترین پیکربندی ----------------
    if results:
        best = results[0]
        print("\n" + "=" * 118)
        print(f"  حساسیت به کارمزد — بهترین پیکربندی: RSI {best['rsi']}، "
              f"stop {best['stop']}، target {best['target']}، risk {best['risk']}%")
        print("=" * 118)
        rr = [x for x in best["rsi"].split("-")]
        print(f"{'کارمزد رفت‌وبرگشت':>20}{'میانه بازده%':>16}{'به تفکیک نماد':>50}")
        print("-" * 118)
        for fee in [0.0, 0.2, 0.4, 0.7, 1.0, 1.4, 2.0]:
            p = StrategyParams(
                rsi_min=float(rr[0]), rsi_max=float(rr[1]),
                atr_stop_mult=best["stop"], atr_target_mult=best["target"],
                min_atr_pct=best["min_atr"], max_hold_days=20, fee_pct=fee,
            )
            rets = []
            for s in SYMS:
                _, _, st = simulate(data[s], p, capital=CAP, risk_pct=best["risk"], symbol=s)
                rets.append(st["return_pct"] if st else 0.0)
            detail = "  ".join(f"{s.split('USDT')[0]}:{v:+.0f}" for s, v in zip(SYMS, rets))
            print(f"{fee:>19.1f}%{median(rets):>+16.1f}{detail:>50}")


if __name__ == "__main__":
    main()
