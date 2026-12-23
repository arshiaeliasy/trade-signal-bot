# -*- coding: utf-8 -*-
"""
مقایسه‌ی تایم‌فریم — ساعتی در برابر روزانه، با عدد واقعی.

چرا این ابزار لازم است؟
    غریزه می‌گوید «ساعتی بیشتر سیگنال می‌دهد، پس بیشتر سود می‌دهد».
    ولی دو چیز این را خنثی می‌کند:
      ۱. هر معامله‌ی اضافه یعنی کارمزد اضافه.
      ۲. در تایم‌فریم کوتاه، بخش بزرگی از حرکت «نویز» است نه روند.
    این ابزار همان استراتژی را روی چند تایم‌فریم اجرا می‌کند تا ببینید
    واقعاً کدام بهتر است.

اجرا:
    python -m tradebot.timeframes
    python -m tradebot.timeframes --pairs BTCTMN,ETHTMN --intervals 1h,4h,1d
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.httpnet import HttpClient, NetError, PermanentError
from tradebot.strategy import Candle, StrategyParams, simulate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(HERE, "output")

INTERVAL_MINUTES = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}
BARS_PER_YEAR = {k: int(365 * 24 * 60 / v) for k, v in INTERVAL_MINUTES.items()}


def median(xs):
    xs = sorted(xs)
    if not xs:
        return 0.0
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


# ----------------------------------------------------------------------------
# دریافت کندل در تایم‌فریم دلخواه (والکس، ساختار UDF)
# ----------------------------------------------------------------------------


def fetch_candles(base_url: str, pair: str, interval: str, limit: int,
                  http: HttpClient, resolution: str) -> List[Candle]:
    """
    دریافت کندل با صفحه‌بندی.

    `resolution` رشته‌ای است که صرافی قبول می‌کند (والکس: "60" برای ساعتی،
    "240" برای ۴ساعته، "1D" برای روزانه). این را از آداپتور صرافی می‌گیریم
    تا نگاشت تایم‌فریم در یک جا باشد.
    """
    to = int(datetime.now(timezone.utc).timestamp())
    mins = INTERVAL_MINUTES[interval]
    out: Dict[int, Candle] = {}
    cap = 700           # سقف محافظه‌کارانه در هر درخواست
    per_request = cap if limit > cap else max(60, limit)
    cursor = to
    requests = 0

    while len(out) < limit and requests < 10:
        frm = cursor - per_request * mins * 60
        data = http.get_json(base_url, params={
            "symbol": pair, "resolution": resolution, "from": frm, "to": cursor,
        })
        requests += 1
        if not isinstance(data, dict) or data.get("s") != "ok":
            if out:
                break
            raise RuntimeError(f"کندل {interval} برای {pair} نیامد: {str(data)[:120]}")
        t = data.get("t") or []
        o = data.get("o") or []
        h = data.get("h") or []
        l = data.get("l") or []
        c = data.get("c") or []
        v = data.get("v") or []
        before = len(out)
        lo = None
        for i in range(min(len(t), len(c))):
            try:
                ts = int(t[i]) * 1000
                out[ts] = Candle(ts, float(o[i]), float(h[i]), float(l[i]),
                                 float(c[i]), float(v[i]) if i < len(v) else 0.0)
                if lo is None or int(t[i]) < lo:
                    lo = int(t[i])
            except (TypeError, ValueError, IndexError):
                continue
        if len(out) == before or lo is None:
            break
        cursor = lo

    return [out[k] for k in sorted(out)][-limit:]


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="مقایسه‌ی تایم‌فریم با عدد واقعی")
    ap.add_argument("--pairs", default="BTCTMN,ETHTMN,SOLTMN,BNBTMN,XRPTMN")
    ap.add_argument("--intervals", default="1h,4h,1d")
    ap.add_argument("--limit", type=int, default=1000,
                    help="تعداد کندل برای هر تایم‌فریم")
    ap.add_argument("--capital", type=float, default=10_000_000.0)
    ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--fee", type=float, default=0.7)
    ap.add_argument("--url", default="https://api.wallex.ir/v1/udf/history")
    args = ap.parse_args(argv)

    pairs = [p.strip().upper() for p in args.pairs.split(",") if p.strip()]
    requested = [i.strip() for i in args.intervals.split(",") if i.strip()]
    intervals = [i for i in requested if i in INTERVAL_MINUTES]
    skipped = [i for i in requested if i not in INTERVAL_MINUTES]
    if skipped:
        print(f"  ⚠️ تایم‌فریم‌های ناشناخته نادیده گرفته شد: {', '.join(skipped)}")
    if not intervals:
        print("  ⛔️ هیچ تایم‌فریم معتبری انتخاب نشد.")
        return 2

    print("=" * 100)
    print("  مقایسه‌ی تایم‌فریم — همان استراتژی، بازه‌های زمانی مختلف")
    print("=" * 100)
    print(f"  نمادها: {', '.join(pairs)}")
    print(f"  تایم‌فریم‌ها: {', '.join(intervals)}")
    print(f"  کارمزد رفت‌وبرگشت: {args.fee}%  |  ریسک هر معامله: {args.risk}%")
    print()

    http = HttpClient(timeout=40)

    # نگاشت تایم‌فریم به رزولوشن، از خود آداپتور صرافی گرفته می‌شود
    resolution_map = {"15m": "15", "1h": "60", "4h": "240", "1d": "1D", "1D": "1D"}
    try:
        from tradebot.exchanges import WallexExchange
        for k, v in WallexExchange.RESOLUTIONS.items():
            if k in INTERVAL_MINUTES or k == "1D":
                resolution_map[k] = v
    except Exception:
        pass

    data: Dict[str, Dict[str, List[Candle]]] = {}

    for interval in intervals:
        res = resolution_map.get(interval, interval)
        for pair in pairs:
            key = f"{pair}:{interval}"
            try:
                cs = fetch_candles(args.url, pair, interval, args.limit, http, res)
                if len(cs) >= 120:
                    data[key] = cs
                    first = datetime.fromtimestamp(cs[0].ts/1000, tz=timezone.utc).strftime("%Y-%m-%d")
                    last = datetime.fromtimestamp(cs[-1].ts/1000, tz=timezone.utc).strftime("%Y-%m-%d")
                    span_days = (cs[-1].ts - cs[0].ts) / 86_400_000
                    print(f"  ✅ {key:<16} {len(cs):>5} کندل  ({first} تا {last}) = {span_days:.0f} روز")
                else:
                    print(f"  ⚠️ {key:<16} فقط {len(cs)} کندل — کافی نیست")
            except Exception as e:
                print(f"  ⛔️ {key:<16} {str(e)[:70]}")

    if not data:
        print("\n  داده‌ای دریافت نشد.")
        return 2

    # ------------------------------------------------ محاسبه
    print()
    print("=" * 100)
    print("  نتیجه بر اساس تایم‌فریم")
    print("=" * 100)

    p_template = StrategyParams(fee_pct=args.fee)
    summary: Dict[str, dict] = {}

    for interval in intervals:
        rows = []
        for pair in pairs:
            cs = data.get(f"{pair}:{interval}")
            if not cs:
                continue
            _, trades, st = simulate(cs, StrategyParams(fee_pct=args.fee),
                                     capital=args.capital, risk_pct=args.risk)
            if not st:
                continue
            years = len(cs) * INTERVAL_MINUTES[interval] / (365 * 24 * 60)
            if years < 0.5:
                ann = None      # بازه کوتاه است؛ سالانه‌سازی گمراه‌کننده می‌شود
            else:
                ann = ((st["final_equity"] / args.capital) ** (1 / years) - 1) * 100
            rows.append({
                "pair": pair, "trades": st["n_trades"],
                "return": st["return_pct"], "annual": ann,
                "years": years,
                "pf": st["profit_factor"], "dd": st["max_dd_pct"],
                "exp": st["expectancy_r"], "win": st["win_rate"],
                "fees": st["total_fees"] / args.capital * 100,
                "hold": st["avg_hold_days"], "bh": st["buy_hold_pct"],
            })

        if not rows:
            continue

        ann_vals = [r["annual"] for r in rows if r["annual"] is not None]
        summary[interval] = {
            "trades_median": median([r["trades"] for r in rows]),
            "return_median": median([r["return"] for r in rows]),
            "annual_median": median(ann_vals) if ann_vals else None,
            "years": rows[0]["years"] if rows else 0.0,
            "exp_median": median([r["exp"] for r in rows]),
            "pf_median": median([r["pf"] for r in rows]),
            "dd_median": median([r["dd"] for r in rows]),
            "fees_median": median([r["fees"] for r in rows]),
            "hold_median": median([r["hold"] for r in rows]),
            "positive": sum(1 for r in rows if r["return"] > 0),
            "total": len(rows),
            "rows": rows,
        }

        print(f"\n  ── تایم‌فریم {interval} ──")
        print(f"  {'نماد':<10}{'معامله':>8}{'بازده%':>10}{'سالانه%':>10}{'PF':>7}"
              f"{'افت%':>8}{'امیدR':>9}{'برد%':>7}{'کارمزد%':>9}{'نگه‌داری(روز)':>14}{'B&H%':>10}")
        print("  " + "-" * 96)
        for r in sorted(rows, key=lambda x: x["exp"], reverse=True):
            pf = "inf" if math.isinf(r["pf"]) else f"{r['pf']:.2f}"
            ann_s = f"{r['annual']:+.1f}" if r["annual"] is not None else "—"
            print(f"  {r['pair']:<10}{r['trades']:>8}{r['return']:>+10.1f}{ann_s:>10}"
                  f"{pf:>7}{r['dd']:>8.1f}{r['exp']:>+9.3f}{r['win']:>7.1f}"
                  f"{r['fees']:>9.1f}{r['hold']:>14.1f}{r['bh']:>+10.1f}")

    # ------------------------------------------------ جمع‌بندی
    print()
    print("=" * 100)
    print("  جمع‌بندی: کدام تایم‌فریم بهتر بود؟")
    print("=" * 100)
    print(f"  {'تایم‌فریم':<12}{'معامله (میانه)':>16}{'بازده٪':>10}{'سالانه٪':>10}"
          f"{'امیدR':>9}{'افت٪':>8}{'کارمزد٪':>10}{'سودده':>10}")
    print("  " + "-" * 90)
    order = list(summary.keys())
    for iv in order:
        s = summary[iv]
        ann_s = f"{s['annual_median']:+.1f}" if s["annual_median"] is not None else "—"
        print(f"  {iv:<12}{s['trades_median']:>16.0f}{s['return_median']:>+10.1f}"
              f"{ann_s:>10}{s['exp_median']:>+9.3f}"
              f"{s['dd_median']:>8.1f}{s['fees_median']:>10.1f}"
              f"{s['positive']:>5}/{s['total']:<4}")

    # ------------------------------------------------ تفسیر
    print()
    print("=" * 100)
    print("  این اعداد چه می‌گویند؟")
    print("=" * 100)
    if "1d" in summary and "1h" in summary:
        d, h = summary["1d"], summary["1h"]
        print(f"  • ساعتی {h['trades_median']:.0f} معامله در برابر روزانه "
              f"{d['trades_median']:.0f} معامله (میانه).")
        print(f"    یعنی ساعتی حدود {h['trades_median']/max(d['trades_median'],1):.0f} برابر "
              f"معامله‌ی بیشتر = همین‌قدر کارمزد بیشتر.")
        print(f"  • کارمزد پرداختی (میانه): ساعتی {h['fees_median']:.1f}% "
              f"در برابر روزانه {d['fees_median']:.1f}%.")
        print(f"  • میانه‌ی امید ریاضی: ساعتی {h['exp_median']:+.3f}R "
              f"در برابر روزانه {d['exp_median']:+.3f}R.")
        if h["exp_median"] < d["exp_median"]:
            print()
            print("  ⚠️ در این آزمون، تایم‌فریم ساعتی **بدتر** بود.")
            print("     دلیلش این است که در تایم‌فریم کوتاه، بخش زیادی از حرکت")
            print("     «نویز» است نه روند. استراتژی روندی در نویز ضرر می‌دهد و")
            print("     هر معامله هم کارمزد دارد.")
        else:
            print()
            print("  ℹ️ در این آزمون ساعتی بهتر بود، ولی تعداد معاملات و کارمزد")
            print("     را هم در نظر بگیرید. با کارمزد بالاتر نتیجه عوض می‌شود.")
        print()
        print("  📌 نکته‌ی مهم: تعداد معاملات بیشتر به‌تنهایی ارزش نیست.")
        print("     ارزش = امید ریاضی مثبت × تعداد کافی. اگر هر معامله امید")
        print("     منفی داشته باشد، معامله‌ی بیشتر یعنی ضرر بیشتر.")

    out = os.path.join(OUT_DIR, "timeframe_compare.json")
    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"generated": datetime.now(timezone.utc).isoformat(),
                       "summary": {k: {kk: vv for kk, vv in v.items() if kk != "rows"}
                                   for k, v in summary.items()},
                       "detail": {k: v["rows"] for k, v in summary.items()}},
                      f, ensure_ascii=False, indent=1)
        print(f"\n  نتیجه ذخیره شد: {out}")
    except OSError as e:
        # ذخیره‌ی فایل اختیاری است؛ نباید نتیجه را از بین ببرد
        print(f"\n  ⚠️ ذخیره‌ی فایل ممکن نشد ({e}). نتیجه در بالا نمایش داده شد.")
    print("=" * 100)
    return 0


if __name__ == "__main__":
    sys.exit(main())
