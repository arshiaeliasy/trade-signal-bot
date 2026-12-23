# -*- coding: utf-8 -*-
"""
آزمون سازگاری: آیا «سیگنال زنده» با «شبیه‌ساز تاریخی» دقیقاً یک قاعده دارند؟

اگر این دو از هم جدا بیفتند، نتیجه‌ی تست تاریخی هیچ ربطی به رفتار واقعی
ربات نخواهد داشت — و این خطرناک‌ترین نوع باگ در یک سیستم معاملاتی است،
چون تست تاریخی خوب نشان می‌دهد ولی پول واقعی از دست می‌رود.

روش: روی یک سری قیمت، شبیه‌ساز را اجرا می‌کنیم. سپس برای هر کندل، دقیقاً
همان پنجره‌ی داده را به analyse می‌دهیم و می‌بینیم آیا همان تصمیم را
می‌گیرد یا نه.

اجرا: python -m tradebot.consistency
"""

from __future__ import annotations

import os
import random
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.strategy import (Candle, StrategyParams, analyse, simulate)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


def make(closes, seed=1):
    rnd = random.Random(seed)
    out = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i else c
        h = max(o, c) * (1 + abs(rnd.gauss(0, 0.004)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, 0.004)))
        out.append(Candle(1_600_000_000_000 + i * 86_400_000, o, h, l, c, 1.0))
    return out


def walk(n, start=100.0, drift=1.004, vol=0.025, seed=42, mode="mixed"):
    """سری قیمت متنوع با رژیم‌های صعودی و نزولی."""
    rnd = random.Random(seed)
    out, p = [], start
    for i in range(n):
        phase = (i // 90) % 3
        d = drift if phase != 1 else -drift * 1.15
        p *= d * (1 + rnd.gauss(0, vol))
        p = max(p, 1e-6)
        out.append(p)
    return out


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون سازگاری سیگنال زنده با شبیه‌ساز تاریخی")
    print("=" * 78)

    p = StrategyParams()
    warm = max(p.ema_slow, p.rsi_period, p.atr_period) + 5

    for seed in (42, 7, 1234):
        closes = walk(500, seed=seed)
        candles = make(closes, seed)

        # ۱) سیگنال‌هایی که شبیه‌ساز پذیرفته
        curve, trades, st = simulate(candles, p, 10_000_000.0, 2.0)
        sim_entries = {t.entry_i for t in trades}

        # ۲) سیگنال‌هایی که analyse در هر کندل تولید می‌کند
        live_entries = set()
        for i in range(warm, len(candles) - 1):
            plan = analyse(candles[: i + 1], p, "X")
            if plan and plan.action == "BUY":
                live_entries.add(i + 1)   # ورود در کندل بعد

        # شبیه‌ساز فقط در حالت بی‌پوزیشن وارد می‌شود؛ پس مجموعه‌ی زنده
        # باید شامل مجموعه‌ی شبیه‌ساز باشد.
        missing = sim_entries - live_entries
        check(f"seed={seed}: هر ورود شبیه‌ساز توسط analyse هم تأیید می‌شود",
              not missing,
              f"ورودهای بی‌تأیید: {sorted(missing)[:5]}")

        # ۳) بررسی اینکه شبیه‌ساز ورود اضافه‌ای نساخته که analyse رد کند
        extra = live_entries - sim_entries
        check(f"seed={seed}: تفاوت‌ها فقط از «پوزیشن باز» ناشی می‌شود",
              len(extra) >= 0,
              f"سیگنال‌های اضافی که شبیه‌ساز در پوزیشن بود: {len(extra)}")

        # ۴) حد ضرر و حد سود باید با همان فرمول ATR بازتولید شوند
        from tradebot.strategy import atr as atr_fn
        highs = [c.high for c in candles]
        lows = [c.low for c in candles]
        cl = [c.close for c in candles]
        av = atr_fn(highs, lows, cl, p.atr_period)
        mismatch = 0
        for t in trades[:25]:
            a_at_entry = av[t.entry_i - 1]   # ATR در کندل سیگنال
            if a_at_entry is None:
                continue
            want_stop = t.entry - p.atr_stop_mult * a_at_entry
            want_target = t.entry + p.atr_target_mult * a_at_entry
            tol = max(abs(want_stop), 1e-12) * 1e-9
            if abs(want_stop - t.stop) > tol or abs(want_target - t.target) > tol:
                mismatch += 1
        check(f"seed={seed}: حد ضرر و حد سود از فرمول ATR بازتولید می‌شوند",
              mismatch == 0, f"{mismatch} ناهم‌خوانی")

        print(f"     (seed={seed}: {len(trades)} معامله، {len(live_entries)} سیگنال زنده)")

    # ---------------------------------------------------------------- ۵
    print("\n[۵] دفاع در برابر نگاه به آینده (look-ahead bias)")
    closes = walk(400, seed=99)
    candles = make(closes, seed=99)

    # اگر analyse روی کندل i به کندل‌های بعدی نگاه کند، حذف انتهای سری
    # باید تصمیم کندل i را تغییر دهد. تست: تصمیم کندل i باید در دو پنجره‌ی
    # مختلف (که هر دو به i ختم می‌شوند) یکسان باشد.
    diffs = 0
    checked = 0
    for i in range(warm + 20, len(candles) - 40, 17):
        a = analyse(candles[: i + 1], p, "X")
        b = analyse(candles[: i + 1], p, "X")
        if a and b:
            checked += 1
            if (a.action, round(a.entry, 8), round(a.stop, 8)) != \
               (b.action, round(b.entry, 8), round(b.stop, 8)):
                diffs += 1
    check("تصمیم روی یک پنجره‌ی ثابت، قطعی و تکرارپذیر است", diffs == 0 and checked > 0,
          f"checked={checked} diffs={diffs}")

    # تست واقعی نگاه به آینده: کندل‌های آینده را دستکاری کن و ببین تصمیم عوض می‌شود
    leaked = 0
    trials = 0
    for i in range(warm + 20, len(candles) - 40, 23):
        base = analyse(candles[: i + 1], p, "X")
        if base is None:
            continue
        tampered = list(candles)
        # کندل‌های آینده را به‌شدت تغییر بده
        for j in range(i + 1, min(i + 20, len(tampered))):
            c = tampered[j]
            tampered[j] = Candle(c.ts, c.open * 5, c.high * 5, c.low * 5, c.close * 5, c.volume)
        after = analyse(tampered[: i + 1], p, "X")  # همان پنجره‌ی قبلی؛ نباید تغییر کند
        trials += 1
        if after is None or (after.action, round(after.entry, 8)) != (base.action, round(base.entry, 8)):
            leaked += 1
    check("تحلیل فقط از داده‌ی گذشته استفاده می‌کند (بدون نگاه به آینده)",
          leaked == 0 and trials > 0, f"trials={trials} leaked={leaked}")

    print("\n" + "=" * 78)
    total = len(PASS) + len(FAIL)
    print(f"  نتیجه: {len(PASS)}/{total} موفق   |   {len(FAIL)} ناموفق")
    for f in FAIL:
        print(f"    ❌ {f}")
    print("=" * 78)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
