# -*- coding: utf-8 -*-
"""
خودآزمایی مغز سیستم روی داده‌ی واقعی.

چرا داده‌ی بایننس؟ چون از این محیط، api.nobitex.ir مسدود است.
ساختار روند بازار کریپتو در نوبیتکس و بایننس یکی است (آربیتراژ آن‌ها را
کنار هم نگه می‌دارد)؛ تفاوت اصلی نوسانِ نرخ دلار/تومان است که در بخش
«محدودیت‌ها» در گزارش ذکر می‌شود.

اجرا:
    python -m tradebot.selfcheck
"""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.strategy import Candle, StrategyParams, analyse, size_position, simulate

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
API = "https://data-api.binance.vision/api/v3/klines"

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]


def fetch_daily(symbol: str, start="2019-01-01", end="2026-12-12"):
    os.makedirs(DATA_DIR, exist_ok=True)
    cache = os.path.join(DATA_DIR, f"{symbol}_1d_nobitexproxy.csv")
    if os.path.exists(cache):
        with open(cache, "r", encoding="utf-8") as f:
            rows = [l.strip().split(",") for l in f if l.strip()]
        return [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))
                for r in rows]

    start_ms = int(datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    out = []
    cur = start_ms
    while cur < end_ms:
        url = f"{API}?symbol={symbol}&interval=1d&startTime={cur}&endTime={end_ms}&limit=1000"
        req = urllib.request.Request(url, headers={"User-Agent": "selfcheck/1.0"})
        with urllib.request.urlopen(req, timeout=40) as r:
            batch = json.loads(r.read().decode())
        if not batch:
            break
        for k in batch:
            out.append(Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
        nxt = int(batch[-1][0]) + 86_400_000
        if nxt <= cur:
            break
        cur = nxt
        if len(batch) < 1000:
            break

    with open(cache, "w", encoding="utf-8") as f:
        for c in out:
            f.write(f"{c.ts},{c.open},{c.high},{c.low},{c.close},{c.volume}\n")
    return out


def run_all():
    print("=" * 100)
    print("  خودآزمایی استراتژی روی داده‌ی روزانه (پروکسی بایننس برای ساختار بازار)")
    print("=" * 100)

    configs = {
        "پیش‌فرض (EMA20/50، RSI 45-68، ATR 2/3)": StrategyParams(),
        "محافظه‌کار (RSI 45-60، نوسان حداقل ۲٪)": StrategyParams(rsi_max=60, min_atr_pct=2.0),
        "بلندمدت (EMA50/200)": StrategyParams(ema_fast=50, ema_slow=200),
        "بدون فیلتر نوسان": StrategyParams(min_atr_pct=0.0),
        "خروج سریع‌تر (۱۰ روز)": StrategyParams(max_hold_days=10, atr_target_mult=2.0),
    }

    all_rows = []
    for symbol in SYMBOLS:
        try:
            candles = fetch_daily(symbol)
        except Exception as e:
            print(f"  {symbol}: دریافت داده ناموفق ({e})")
            continue
        first = datetime.fromtimestamp(candles[0].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        last = datetime.fromtimestamp(candles[-1].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        print(f"\n### {symbol}  ({len(candles):,} کندل روزانه، {first} تا {last})")
        print(f"{'پیکربندی':<44}{'بازده%':>10}{'B&H%':>10}{'معامله':>8}{'برد%':>8}"
              f"{'PF':>7}{'افت%':>8}{'امیدR':>9}{'کارمزد%':>9}")
        print("-" * 100)
        for name, p in configs.items():
            _, trades, st = simulate(candles, p, capital=10_000_000.0, risk_pct=1.0, symbol=symbol)
            if not st:
                continue
            pf = "inf" if math.isinf(st["profit_factor"]) else f"{st['profit_factor']:.2f}"
            fees_pct = st["total_fees"] / 10_000_000.0 * 100
            print(f"{name:<44}{st['return_pct']:>+10.1f}{st['buy_hold_pct']:>+10.1f}"
                  f"{st['n_trades']:>8}{st['win_rate']:>8.1f}{pf:>7}{st['max_dd_pct']:>8.1f}"
                  f"{st['expectancy_r']:>+9.3f}{fees_pct:>9.1f}")
            all_rows.append({"symbol": symbol, "config": name, **st})

    # ---------------- جمع‌بندی ----------------
    print("\n" + "=" * 100)
    print("  جمع‌بندی: میانه‌ی بازده هر پیکربندی روی همه‌ی نمادها")
    print("=" * 100)
    print(f"{'پیکربندی':<44}{'میانه بازده%':>14}{'میانه B&H%':>14}{'بهترین%':>10}{'بدترین%':>10}")
    print("-" * 100)
    summary = {}
    for name in configs:
        vals = sorted(r["return_pct"] for r in all_rows if r["config"] == name)
        bh = sorted(r["buy_hold_pct"] for r in all_rows if r["config"] == name)
        if not vals:
            continue
        mid = vals[len(vals) // 2]
        summary[name] = mid
        print(f"{name:<44}{mid:>+14.1f}{bh[len(bh)//2]:>+14.1f}{vals[-1]:>+10.1f}{vals[0]:>+10.1f}")

    print("\n" + "=" * 100)
    print("  نمونه‌ی پلن معامله‌ای روی آخرین کندل هر نماد (پیکربندی پیش‌فرض)")
    print("=" * 100)
    p = StrategyParams()
    for symbol in SYMBOLS:
        try:
            candles = fetch_daily(symbol)
        except Exception:
            continue
        plan = analyse(candles, p, symbol)
        if not plan:
            continue
        plan = size_position(plan, capital=8_000_000.0, risk_per_trade_pct=1.0)
        dt = datetime.fromtimestamp(candles[-1].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        print(f"\n{symbol}  (کندل {dt})")
        print(f"   وضعیت      : {plan.action}  |  اطمینان: {plan.confidence}%  |  روند: {plan.trend}")
        print(f"   قیمت/ورود  : {plan.entry:,.6g}   حد ضرر: {plan.stop:,.6g}   حد سود: {plan.target:,.6g}")
        print(f"   RSI: {plan.rsi_value:.1f}   نوسان روزانه: {plan.atr_pct:.2f}٪   R:R = {plan.rr:.2f}")
        print(f"   حجم: {plan.qty:.8g}  |  ارزش پوزیشن: {plan.notional:,.0f}$  |  ریسک: {plan.risk_amount:,.0f}$")
        if plan.blockers:
            for b in plan.blockers:
                print(f"   مانع: {b}")

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "output", "selfcheck_strategy.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_rows, f, ensure_ascii=False, indent=1)
    print(f"\nداده خام ذخیره شد: {out_path}")
    return all_rows


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    run_all()
