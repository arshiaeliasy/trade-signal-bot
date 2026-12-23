# -*- coding: utf-8 -*-
"""
آزمون ارزیاب سیگنال.

مهم‌ترین چیزی که باید درست باشد: تشخیص «اول حد ضرر خورد یا اول حد سود؟».
اگر این غلط باشد، ابزار به شما دروغ می‌گوید و بدتر از نداشتنش است.

اجرا: python -m tradebot.signaltest
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.signal import (ParsedSignal, evaluate_signal, parse_signal, verdict)
from tradebot.strategy import Candle

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


TS = 1_700_000_000_000
DAY = 86_400_000


def mk(rows):
    """rows: [(open, high, low, close), ...]"""
    return [Candle(TS + i * DAY, o, h, l, c, 1.0) for i, (o, h, l, c) in enumerate(rows)]


# ============================================================================


def t_parse():
    print("\n[۱] تجزیه‌ی متن سیگنال")
    s = parse_signal("BTCUSDT خرید | ورود: 47500 | حد ضرر: 45000 | هدف: 52000")
    check("نماد پیدا شد", s.pair == "BTCUSDT", s.pair)
    check("جهت خرید تشخیص داده شد", s.side == "long", s.side)
    check("قیمت ورود", s.entry == 47500.0, str(s.entry))
    check("حد ضرر", s.stop == 45000.0, str(s.stop))
    check("حد سود", s.target == 52000.0, str(s.target))
    check("سیگنال معتبر است", s.validate() == [], str(s.validate()))

    s2 = parse_signal("سیگنال فروش ETHUSDT\nحد ضرر 3600\nهدف 3200\nورود 3500")
    check("جهت فروش تشخیص داده شد", s2.side == "short", s2.side)
    check("ورود و حد ضرر و هدف درست", 
          (s2.entry, s2.stop, s2.target) == (3500.0, 3600.0, 3200.0),
          f"{s2.entry},{s2.stop},{s2.target}")
    check("سیگنال فروش معتبر است", s2.validate() == [], str(s2.validate()))

    # اعداد با جداکننده و فارسی
    s3 = parse_signal("خرید BTCTMN\nقیمت ورود: ۱۴٬۰۰۰٬۰۰۰٬۰۰۰\nحد ضرر: ۱۳٬۵۰۰٬۰۰۰٬۰۰۰\nهدف: ۱۵٬۰۰۰٬۰۰۰٬۰۰۰")
    check("اعداد فارسی خوانده شدند", s3.entry == 14_000_000_000.0, str(s3.entry))
    check("جداکننده‌ی فارسی حذف شد", s3.stop == 13_500_000_000.0, str(s3.stop))
    check("هدف درست", s3.target == 15_000_000_000.0, str(s3.target))

    # انگلیسی
    s4 = parse_signal("LONG BTCUSDT entry 47500 stop loss 45000 target 52000")
    check("متن انگلیسی تجزیه شد", s4.pair == "BTCUSDT" and s4.side == "long", f"{s4.pair},{s4.side}")
    check("مقادیر انگلیسی درست", (s4.entry, s4.stop, s4.target) == (47500.0, 45000.0, 52000.0),
          f"{s4.entry},{s4.stop},{s4.target}")

    # سیگنال ناقص
    s5 = parse_signal("BTC رشد می‌کند")
    check("متن بی‌ساختار هشدار می‌دهد", len(s5.validate()) >= 2, str(s5.validate()))

    # اعتبارسنجی منطقی: حد ضرر بالای ورود در خرید
    bad = ParsedSignal(pair="X", side="long", entry=100, stop=110, targets=[120])
    check("حد ضرر غلط در خرید تشخیص داده می‌شود",
          any("حد ضرر" in p for p in bad.validate()), str(bad.validate()))

    bad2 = ParsedSignal(pair="X", side="long", entry=100, stop=90, targets=[95])
    check("هدف زیر ورود در خرید تشخیص داده می‌شود",
          any("حد سود" in p for p in bad2.validate()))


def t_outcome_target():
    print("\n[۲] برنده شدن: اول حد سود می‌خورد")
    # ورود 100، حد ضرر 90، هدف 120
    rows = [(100, 101, 99, 100)] + [(100, 121, 99, 118)]   # کندل دوم به هدف می‌رسد
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    r = evaluate_signal(haz, sig)
    check("نتیجه «حد سود» است", r.outcome == "target", r.outcome)
    check("قیمت خروج = هدف", r.exit_price == 120.0, str(r.exit_price))
    check("R برابر ۲", abs(r.r_multiple - 2.0) < 1e-9, str(r.r_multiple))
    check("تعداد کندل درست", r.bars_held == 1, str(r.bars_held))
    check("ورود پیدا شد", r.entry_ok)


def t_outcome_stop():
    print("\n[۳] باختن: اول حد ضرر می‌خورد")
    rows = [(100, 101, 99, 100)] + [(100, 101, 89, 91)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    r = evaluate_signal(haz, sig)
    check("نتیجه «حد ضرر» است", r.outcome == "stop", r.outcome)
    check("R برابر منفی یک", abs(r.r_multiple + 1.0) < 1e-9, str(r.r_multiple))


def t_ambiguous():
    print("\n[۴] حالت مبهم: در یک کندل هر دو لمس می‌شوند")
    # کندل دوم هم به 121 (هدف) و هم به 89 (حد ضرر) می‌رسد
    rows = [(100, 101, 99, 100)] + [(100, 121, 89, 110)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    r = evaluate_signal(haz, sig)
    check("محافظه‌کارانه «حد ضرر» فرض می‌شود", r.outcome == "stop", r.outcome)
    check("این محافظه‌کاری توضیح داده می‌شود", "محافظه" in r.detail, r.detail)


def t_stop_first_then_target():
    print("\n[۵] حد ضرر اول، بعد هدف (ترتیب مهم است)")
    rows = [(100, 101, 99, 100), (100, 101, 89, 91), (91, 125, 90, 124)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    r = evaluate_signal(haz, sig)
    check("حد ضرر اول تشخیص داده شد (نه هدف)", r.outcome == "stop", r.outcome)
    check("تعداد کندل = ۱ (لحظه‌ی حد ضرر)", r.bars_held == 1, str(r.bars_held))


def t_short():
    print("\n[۶] معامله‌ی فروش")
    rows = [(100, 101, 99, 100), (100, 101, 79, 82)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="short", entry=100.0, stop=110.0, targets=[80.0])
    r = evaluate_signal(haz, sig)
    check("فروش: حد سود خورد", r.outcome == "target", r.outcome)
    check("فروش: R برابر ۲", abs(r.r_multiple - 2.0) < 1e-9, str(r.r_multiple))

    rows2 = [(100, 101, 99, 100), (100, 111, 99, 108)]
    r2 = evaluate_signal(mk(rows2), sig)
    check("فروش: حد ضرر خورد", r2.outcome == "stop", r2.outcome)
    check("فروش: R برابر منفی یک", abs(r2.r_multiple + 1.0) < 1e-9, str(r2.r_multiple))


def t_open_and_tracking():
    print("\n[۷] سیگنال هنوز باز + ردیابی سود شناور")
    rows = [(100, 101, 99, 100), (100, 112, 98, 111), (111, 115, 108, 114)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[130.0])
    r = evaluate_signal(haz, sig)
    check("نتیجه «باز» است", r.outcome == "open", r.outcome)
    check("بیشترین سود شناور ۱.۵R ثبت شد",
          abs(r.max_favorable_r - 1.5) < 1e-9, str(r.max_favorable_r))
    check("بدترین زیان شناور -۰.۲R ثبت شد",
          abs(r.max_adverse_r + 0.2) < 1e-9, str(r.max_adverse_r))
    check("خروج روی قیمت آخر", r.exit_price == 114.0, str(r.exit_price))
    check("R فعلی ۱.۴", abs(r.r_multiple - 1.4) < 1e-9, str(r.r_multiple))


def t_stale_entry():
    print("\n[۸] سیگنال کهنه: قیمت ورود دیگر در دسترس نیست")
    rows = [(500, 510, 495, 505) for _ in range(10)]
    haz = mk(rows)
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    r = evaluate_signal(haz, sig)
    check("ورود ناممکن تشخیص داده می‌شود", r.entry_ok is False, str(r.entry_ok))
    check("توضیح «کهنه» داده می‌شود", "لمس نشده" in r.detail, r.detail)


def t_edges():
    print("\n[۹] حالت‌های مرزی")
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=100.0, targets=[120.0])
    r = evaluate_signal(mk([(100, 101, 99, 100)]), sig)
    check("حد ضرر برابر ورود -> بدون کرش", True)
    check("پیام مناسب می‌دهد", "صفر" in r.detail, r.detail)

    r2 = evaluate_signal([], sig)
    check("داده‌ی خالی -> بدون کرش", r2.outcome == "", r2.outcome)

    sig3 = ParsedSignal(pair="X", side="long", entry=0.0, stop=90.0, targets=[120.0])
    r3 = evaluate_signal(mk([(100, 101, 99, 100)]), sig3)
    check("ورود صفر -> بدون کرش", r3.outcome == "" or r3.detail)


def t_verdict():
    print("\n[۱۰] متن تفسیر")
    sig = ParsedSignal(pair="X", side="long", entry=100.0, stop=90.0, targets=[120.0])
    # سناریو: تا ۱.۲R سود رفت و بعد حد ضرر خورد -> باید نکته‌ی مهم بدهد
    rows = [(100, 101, 99, 100), (100, 113, 99, 112), (112, 113, 89, 90)]
    r = evaluate_signal(mk(rows), sig)
    lines = verdict(sig, r, 0.7, 400)
    text = "\n".join(lines)
    check("تفسیر شامل ساختار است", "نسبت سود به زیان" in text)
    check("تفسیر نتیجه را می‌گوید", "حد ضرر خورد" in text)
    check("الگوی «نزدیک بود موفق شود» را نشان می‌دهد",
          "نزدیک بود" in text, text[:200])
    check("تفسیر تگ‌های متوازن دارد",
          text.count("<b>") == text.count("</b>"))

    # سیگنال با نسبت بد
    bad = ParsedSignal(pair="X", side="long", entry=100.0, stop=98.0, targets=[101.0])
    lines2 = verdict(bad, evaluate_signal(mk(rows), bad), 0.7, 400)
    t2 = "\n".join(lines2)
    check("نسبت زیر ۱ هشدار می‌گیرد", "زیر ۱" in t2 or "ضعیف" in t2, t2[:300])
    check("کارمزد بالا هشدار می‌گیرد", "کارمزد" in t2)

    # داده‌ی کم
    lines3 = verdict(sig, r, 0.7, 10)
    check("داده‌ی کم هشدار می‌گیرد", "قابل اتکا نیست" in "\n".join(lines3))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون ارزیاب سیگنال")
    print("=" * 78)
    for fn in (t_parse, t_outcome_target, t_outcome_stop, t_ambiguous,
               t_stop_first_then_target, t_short, t_open_and_tracking,
               t_stale_entry, t_edges, t_verdict):
        fn()

    print("\n" + "=" * 78)
    total = len(PASS) + len(FAIL)
    print(f"  نتیجه: {len(PASS)}/{total} موفق   |   {len(FAIL)} ناموفق")
    for f in FAIL:
        print(f"    ❌ {f}")
    print("=" * 78)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
