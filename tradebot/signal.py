# -*- coding: utf-8 -*-
"""
ارزیاب سیگنال — «این سیگنال واقعاً چه شد؟»

مسئله‌ای که حل می‌کند:
    در کانال‌ها سیگنالی می‌بینید: «بخر، حد ضرر اینجا، هدف آنجا».
    سؤال درست این نیست که «به این کانال اعتماد کنم؟»، بلکه این است که
    «اگر این سیگنال را اجرا می‌کردم، چه می‌شد؟»

این ابزار کاری که هیچ‌کس نمی‌کند را می‌کند: سیگنال را روی **داده‌ی واقعی
بازار** بازپخش می‌کند و می‌گوید در واقعیت چه اتفاقی افتاد.

نکته‌ی کلیدی: «اول حد ضرر خورد یا اول حد سود؟» — این چیزی است که کانال‌ها
هرگز به شما نمی‌گویند. این ابزار با کندل‌های واقعی جواب می‌دهد.

اجرا:
    python -m tradebot.signal --text "BTC خرید، ورود 14000000000، حد ضرر 13500000000، هدف 15000000000"
    python -m tradebot.signal --pair BTCTMN --entry 14000000000 --stop 13500000000 --target 15000000000
    python -m tradebot.signal --pair BTCTMN --file signal.txt --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.exchanges import ExchangeError, build_exchange
from tradebot.httpnet import NetError, PermanentError
from tradebot.money import Quote
from tradebot.strategy import Candle

# ----------------------------------------------------------------------------
# ساختار سیگنال
# ----------------------------------------------------------------------------


@dataclass
class ParsedSignal:
    pair: str = ""
    side: str = "long"
    entry: float = 0.0
    stop: float = 0.0
    targets: List[float] = field(default_factory=list)
    raw: str = ""
    warnings: List[str] = field(default_factory=list)

    @property
    def target(self) -> float:
        return self.targets[0] if self.targets else 0.0

    def validate(self) -> List[str]:
        problems = []
        if not self.pair:
            problems.append("نماد پیدا نشد. با --pair مشخصش کنید (مثل BTCTMN).")
        if not self.entry:
            problems.append("قیمت ورود پیدا نشد. با --entry مشخصش کنید.")
        if not self.stop:
            problems.append("حد ضرر پیدا نشد. با --stop مشخصش کنید.")
        if not self.targets:
            problems.append("حد سود پیدا نشد. با --target مشخصش کنید.")
        if self.entry and self.stop:
            if self.side == "long" and self.stop >= self.entry:
                problems.append("برای خرید، حد ضرر باید زیر قیمت ورود باشد.")
            if self.side == "short" and self.stop <= self.entry:
                problems.append("برای فروش، حد ضرر باید بالای قیمت ورود باشد.")
        if self.entry and self.target:
            if self.side == "long" and self.target <= self.entry:
                problems.append("برای خرید، حد سود باید بالای قیمت ورود باشد.")
            if self.side == "short" and self.target >= self.entry:
                problems.append("برای فروش، حد سود باید زیر قیمت ورود باشد.")
        return problems


# ----------------------------------------------------------------------------
# تجزیه‌ی متن سیگنال
# ----------------------------------------------------------------------------

# اعداد با جداکننده‌ی هزارگان، اعشار، یا پسوند میلیونی
_NUM = r"\d[\d,٬\s]*(?:\.\d+)?"
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")

_STOP_KEYS = ["حد ضرر", "استاپ", "حد زیان", "stop loss", "stoploss", "sl", "حدضرر"]
_TARGET_KEYS = ["حد سود", "هدف اول", "هدف ۱", "هدف1", "تارگت", "tp1", "take profit",
                "target", "هدف", "tp"]
_ENTRY_KEYS = ["قیمت ورود", "نقطه ورود", "ورود", "entry", "buy zone", "خرید در", "انتری"]

# نمادهای رایج + الگوی عمومی USDT/TMN/IRT
_SYMBOL_RE = re.compile(
    r"\b([A-Z]{2,10})\s*[/\-]?\s*(USDT|TMN|IRT|IRR|RLS|BUSD|USDC|USD)\b", re.IGNORECASE
)
_SYMBOL_SIMPLE = re.compile(r"\b([A-Z]{2,6})(USDT|TMN|IRT|RLS)\b")


def _to_number(s: str) -> Optional[float]:
    if not s:
        return None
    t = s.translate(_FA_DIGITS)
    t = t.replace(",", "").replace("٬", "").replace(" ", "").strip()
    # حذف پسوندهای احتمالی
    t = re.sub(r"[^\d.]", "", t)
    if not t:
        return None
    try:
        v = float(t)
        return v if v > 0 else None
    except ValueError:
        return None


def _find_number_after(text: str, keys: Sequence[str], window: int = 40) -> Optional[float]:
    """
    بعد از هر کلیدواژه، اولین عدد را پیدا می‌کند. حساس به بزرگی/کوچکی نیست.
    پنجره‌ی محدود تا عدد کلیدواژه‌ی بعدی گرفته نشود.
    """
    low = text.lower()
    for key in keys:
        k = key.lower()
        start = 0
        while True:
            idx = low.find(k, start)
            if idx < 0:
                break
            tail = text[idx + len(k): idx + len(k) + window]
            m = re.search(_NUM, tail)
            if m:
                v = _to_number(m.group(0))
                if v:
                    return v
            start = idx + len(k)
    return None


def _find_all_numbers_after(text: str, keys: Sequence[str], window: int = 60) -> List[float]:
    low = text.lower()
    out: List[float] = []
    for key in keys:
        k = key.lower()
        start = 0
        while True:
            idx = low.find(k, start)
            if idx < 0:
                break
            tail = text[idx + len(k): idx + len(k) + window]
            for m in re.finditer(_NUM, tail):
                v = _to_number(m.group(0))
                if v and v not in out:
                    out.append(v)
            start = idx + len(k)
    return out


def parse_signal(text: str, default_pair: str = "") -> ParsedSignal:
    """
    متن آزاد سیگنال را به ساختار تبدیل می‌کند.

    این یک تجزیه‌کننده‌ی ساده و شفاف است، نه هوش مصنوعی. اگر متن غیرمعمول
    بود، هشدار می‌دهد و شما با آرگومان‌های خط فرمان مقدار را دستی می‌دهید.
    """
    sig = ParsedSignal(raw=text or "")
    t = sig.raw.translate(_FA_DIGITS)

    # --- نماد ---
    m = _SYMBOL_SIMPLE.search(t.upper()) or _SYMBOL_RE.search(t.upper())
    if m:
        pairs = m.groups()
        sig.pair = (pairs[0] + pairs[1]).upper()
    elif default_pair:
        sig.pair = default_pair.upper()
    else:
        sig.warnings.append("نماد در متن پیدا نشد؛ با --pair بدهید.")

    # --- جهت ---
    low = t.lower()
    short_words = ["فروش", "شورت", "short", "sell", "سل"]
    long_words = ["خرید", "لانگ", "long", "buy", "بای"]
    is_short = any(w in low for w in short_words)
    is_long = any(w in low for w in long_words)
    if is_short and not is_long:
        sig.side = "short"
    elif is_long and not is_short:
        sig.side = "long"
    elif is_short and is_long:
        # هر دو آمده؛ بر اساس ترتیب وقوع تصمیم می‌گیریم
        pos_short = min((low.find(w) for w in short_words if w in low), default=10 ** 9)
        pos_long = min((low.find(w) for w in long_words if w in low), default=10 ** 9)
        sig.side = "short" if pos_short < pos_long else "long"
        sig.warnings.append("هم «خرید» و هم «فروش» در متن بود؛ بر اساس ترتیب انتخاب شد.")
    else:
        sig.warnings.append("جهت معامله صریح نبود؛ «خرید» فرض شد.")

    # --- حد ضرر ---
    sig.stop = _find_number_after(t, _STOP_KEYS) or 0.0

    # --- هدف‌ها ---
    sig.targets = _find_all_numbers_after(t, _TARGET_KEYS)

    # --- ورود ---
    sig.entry = _find_number_after(t, _ENTRY_KEYS) or 0.0

    # اگر ورود پیدا نشد ولی هدف‌ها بودند، ممکن است اولین هدف به‌جای ورود گرفته شده باشد
    if not sig.entry and sig.targets:
        # حذف هدف‌هایی که با حد ضرر یکی‌اند
        sig.targets = [x for x in sig.targets if x != sig.stop]
        if sig.targets:
            sig.entry = sig.targets.pop(0)
            sig.warnings.append(
                "قیمت ورود صریح نبود؛ اولین عدد بعد از کلیدواژه‌ی هدف به‌عنوان ورود فرض شد. "
                "لطفاً بررسی کنید."
            )

    # پاک‌سازی: هدف‌هایی که با ورود یا حد ضرر برابرند حذف شوند
    sig.targets = [x for x in sig.targets if x and x != sig.entry and x != sig.stop]
    # برای خرید، هدف باید بالای ورود باشد
    if sig.entry:
        if sig.side == "long":
            sig.targets = [x for x in sig.targets if x > sig.entry]
        else:
            sig.targets = [x for x in sig.targets if x < sig.entry]

    return sig


# ----------------------------------------------------------------------------
# بازپخش سیگنال روی داده‌ی واقعی
# ----------------------------------------------------------------------------


@dataclass
class EvalResult:
    outcome: str = ""          # target | stop | open | none
    exit_price: float = 0.0
    bars_held: int = 0
    days_held: float = 0.0
    r_multiple: float = 0.0
    max_favorable_r: float = 0.0    # بیشترین سود شناور
    max_adverse_r: float = 0.0      # بدترین زیان شناور
    mfe_price: float = 0.0
    entry_ok: bool = False
    entry_bar: int = -1
    detail: str = ""


def evaluate_signal(candles: Sequence[Candle], sig: ParsedSignal,
                    lookback_bars: int = 5) -> EvalResult:
    """
    سیگنال را روی کندل‌ها بازپخش می‌کند.

    روش: از آخرین کندل به عقب می‌گردیم تا کندلی پیدا شود که قیمت ورود
    در محدوده‌ی آن بوده (یعنی سیگنال قابل اجرا بوده). سپس از آن نقطه
    به بعد را جلو می‌رویم و می‌بینیم اول حد ضرر خورد یا حد سود.

    محافظه‌کاری: اگر در یک کندل هم حد ضرر و هم حد سود لمس شده باشند،
    **حد ضرر** فرض می‌شود. این کار عمدی است تا نتیجه خوش‌بینانه نباشد.
    """
    res = EvalResult()
    if not candles or not sig.entry:
        res.detail = "داده یا قیمت ورود موجود نیست"
        return res

    n = len(candles)
    risk = abs(sig.entry - sig.stop)
    if risk <= 0:
        res.detail = "فاصله‌ی حد ضرر صفر است"
        return res

    # --- پیدا کردن کندل ورود ---
    # از قدیمی‌ترین کندل پنجره به جلو می‌گردیم تا **اولین** کندلی را پیدا
    # کنیم که قیمت ورود در محدوده‌اش بوده. اگر از انتها به عقب بگردیم،
    # آخرین کندل انتخاب می‌شود و مدت نگه‌داری صفر گزارش می‌شود.
    window_start = max(0, n - 1 - lookback_bars)
    entry_i = -1
    for i in range(window_start, n):
        c = candles[i]
        if c.low <= sig.entry <= c.high:
            entry_i = i
            break
    if entry_i < 0:
        # در چند کندل آخر ورود ممکن نشده؛ آخرین کندل را مبنا می‌گیریم
        entry_i = n - 1
        res.entry_ok = False
        res.detail = ("قیمت ورود در هیچ‌کدام از کندل‌های اخیر لمس نشده؛ "
                      "از آخرین کندل به‌عنوان مبنا استفاده شد.")
    else:
        res.entry_ok = True

    res.entry_bar = entry_i
    long_side = sig.side == "long"
    target = sig.target

    # --- بازپخش ---
    # از کندل *بعد از* ورود شروع می‌کنیم. اینکه حد ضرر و حد سود در همان
    # کندل ورود بررسی شوند از نظر واقعیت ممکن است، ولی در گزارش «۰ روز»
    # به کاربر می‌دهد که گمراه‌کننده است.
    mfe = 0.0
    mae = 0.0
    end_i = entry_i
    for i in range(entry_i + 1, n):
        c = candles[i]
        end_i = i
        if long_side:
            fav = (c.high - sig.entry) / risk
            adv = (c.low - sig.entry) / risk
        else:
            fav = (sig.entry - c.low) / risk
            adv = (sig.entry - c.high) / risk
        if fav > mfe:
            mfe = fav
            res.mfe_price = c.high if long_side else c.low
        mae = min(mae, adv)

        hit_stop = (c.low <= sig.stop) if long_side else (c.high >= sig.stop)
        hit_target = (c.high >= target) if long_side else (c.low <= target)

        if hit_stop and hit_target:
            # محافظه‌کارانه: حد ضرر
            res.outcome = "stop"
            res.exit_price = sig.stop
            res.detail = "در یک کندل هر دو لمس شد؛ محافظه‌کارانه حد ضرر فرض شد."
            break
        if hit_stop:
            res.outcome = "stop"
            res.exit_price = sig.stop
            break
        if hit_target:
            res.outcome = "target"
            res.exit_price = target
            break

    if not res.outcome:
        res.outcome = "open"
        res.exit_price = candles[-1].close
        base = "هنوز به حد ضرر یا حد سود نرسیده"
        # اگر ورود در دسترس نبوده، این نکته مهم‌تر است و نباید گم شود
        res.detail = f"{res.detail} | {base}" if res.detail else base

    res.bars_held = end_i - entry_i
    if end_i > entry_i:
        res.days_held = (candles[end_i].ts - candles[entry_i].ts) / 86_400_000.0
    res.max_favorable_r = mfe
    res.max_adverse_r = mae
    if long_side:
        res.r_multiple = (res.exit_price - sig.entry) / risk
    else:
        res.r_multiple = (sig.entry - res.exit_price) / risk
    return res


# ----------------------------------------------------------------------------
# گزارش
# ----------------------------------------------------------------------------


def _fa(n: float, digits: int = 2) -> str:
    d = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
    return f"{n:,.{digits}f}".translate(d)


def verdict(sig: ParsedSignal, res: EvalResult, fee_pct: float,
            avail_bars: int) -> List[str]:
    """تفسیر صادقانه‌ی نتیجه."""
    lines: List[str] = []
    risk = abs(sig.entry - sig.stop)
    reward = abs(sig.target - sig.entry) if sig.target else 0.0
    rr = reward / risk if risk else 0.0

    # --- ارزیابی ساختاری، مستقل از نتیجه ---
    lines.append("<b>۱. ساختار خود سیگنال</b>")
    lines.append(f"   نسبت سود به زیان: {_fa(rr)} به ۱")
    if rr < 1.0:
        lines.append("   ❌ نسبت زیر ۱ است: برای سودده بودن باید بیش از "
                     f"{_fa(100/(1+rr))}٪ معاملات برنده باشند. سیگنال ضعیفی است.")
    elif rr < 1.5:
        lines.append("   ⚠️ نسبت پایین است؛ حاشیه‌ی خطا کم.")
    else:
        lines.append("   ✅ نسبت قابل قبول است.")

    fee_cost_r = (fee_pct / 100.0) * sig.entry / risk if risk else 0.0
    lines.append(f"   هزینه‌ی معامله: {_fa(fee_cost_r)}R "
                 f"(کارمزد {_fa(fee_pct,2)}٪ روی این فاصله‌ی حد ضرر)")
    if fee_cost_r > 0.35:
        lines.append("   ❌ کارمزد بیش از یک‌سوم ریسک شماست. حد ضرر خیلی نزدیک است؛ "
                     "با این ساختار سوددهی سخت است.")
    elif fee_cost_r > 0.2:
        lines.append("   ⚠️ کارمزد نسبت به ریسک بالاست.")

    if not res.entry_ok:
        lines.append("   ⚠️ قیمت ورود در کندل‌های اخیر لمس نشده — سیگنال کهنه است.")
    if avail_bars < 30:
        lines.append(f"   ⚠️ فقط {avail_bars} کندل در دسترس بود؛ نتیجه قابل اتکا نیست.")

    # --- نتیجه ---
    lines.append("")
    lines.append("<b>۲. در واقعیت چه شد</b>")
    if res.outcome == "target":
        lines.append(f"   ✅ حد سود خورد، پس از {_fa(res.days_held,1)} روز "
                     f"({res.bars_held} کندل)")
        lines.append(f"      نتیجه: <b>{_fa(res.r_multiple)}R</b>")
    elif res.outcome == "stop":
        lines.append(f"   ❌ حد ضرر خورد، پس از {_fa(res.days_held,1)} روز "
                     f"({res.bars_held} کندل)")
        lines.append(f"      نتیجه: <b>{_fa(res.r_multiple)}R</b>")
    else:
        lines.append(f"   ⏳ هنوز باز است پس از {_fa(res.days_held,1)} روز")
        lines.append(f"      سود/زیان فعلی: <b>{_fa(res.r_multiple)}R</b>")

    lines.append(f"   بیشترین سود شناور: {_fa(res.max_favorable_r)}R")
    lines.append(f"   بدترین زیان شناور: {_fa(res.max_adverse_r)}R")

    # --- بینش کلیدی ---
    lines.append("")
    lines.append("<b>۳. نکته‌ی مهم</b>")
    if res.outcome == "stop" and res.max_favorable_r >= 0.8:
        lines.append(f"   🔍 قیمت تا {_fa(res.max_favorable_r)}R سود رفته بود و بعد "
                     f"به حد ضرر برگشت. یعنی «نزدیک بود موفق شود» ولی نشد.")
        lines.append("      این الگویی است که کانال‌ها نشان نمی‌دهند.")
    if res.max_adverse_r <= -0.9:
        lines.append(f"   🔍 قیمت تا {_fa(res.max_adverse_r)}R در ضرر رفت. "
                     f"اگر حد ضرر را جابه‌جا می‌کردید، زیان بزرگ‌تری می‌خوردید.")
    if res.outcome == "open" and res.max_favorable_r > 0.5:
        lines.append(f"   🔍 الان {_fa(res.max_favorable_r)}R سود شناور داشته. "
                     f"تصمیم با شماست: سود را بگیرید یا حد ضرر را به سربه‌سر ببرید.")
    if not lines or lines[-1].startswith("<b>۳"):
        lines.append("   نتیجه مطابق طرح پیش رفت؛ نکته‌ی خاصی نیست.")

    return lines


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(
        description="ارزیاب سیگنال — ببینید یک سیگنال در واقعیت چه شد")
    ap.add_argument("--text", help="متن سیگنال (داخل گیومه)")
    ap.add_argument("--file", help="فایل متنی حاوی سیگنال")
    ap.add_argument("--pair", help="نماد، مثل BTCTMN")
    ap.add_argument("--entry", type=float, help="قیمت ورود")
    ap.add_argument("--stop", type=float, help="حد ضرر")
    ap.add_argument("--target", type=float, help="حد سود")
    ap.add_argument("--side", choices=["long", "short"], help="جهت معامله")
    ap.add_argument("--exchange", default="wallex", help="صرافی برای داده")
    ap.add_argument("--fee", type=float, default=0.7, help="کارمزد رفت‌وبرگشت ٪")
    ap.add_argument("--json", action="store_true", help="خروجی JSON")
    args = ap.parse_args(argv)

    # --- ساخت سیگنال ---
    if args.text:
        sig = parse_signal(args.text, default_pair=args.pair or "")
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            sig = parse_signal(f.read(), default_pair=args.pair or "")
    else:
        sig = ParsedSignal(pair=(args.pair or "").upper())

    # آرگومان‌های صریح بر تجزیه‌ی متن اولویت دارند
    if args.pair:
        sig.pair = args.pair.upper()
    if args.entry:
        sig.entry = args.entry
    if args.stop:
        sig.stop = args.stop
    if args.target:
        sig.targets = [args.target]
    if args.side:
        sig.side = args.side

    problems = sig.validate()
    print("=" * 80)
    print("  ارزیاب سیگنال")
    print("=" * 80)
    print(f"  نماد   : {sig.pair or '—'}")
    print(f"  جهت    : {'خرید' if sig.side == 'long' else 'فروش'}")
    print(f"  ورود   : {sig.entry:,.4f}" if sig.entry else "  ورود   : —")
    print(f"  حد ضرر : {sig.stop:,.4f}" if sig.stop else "  حد ضرر : —")
    print(f"  حد سود : {sig.target:,.4f}" if sig.target else "  حد سود : —")
    if sig.warnings:
        print()
        for w in sig.warnings:
            print(f"  ⚠️ {w}")
    if problems:
        print()
        for p in problems:
            print(f"  ❌ {p}")
        print()
        print("  سیگنال ناقص است. مقادیر را با آرگومان‌های خط فرمان بدهید:")
        print('    python -m tradebot.signal --pair BTCTMN --entry 14000000000 '
              '--stop 13500000000 --target 15000000000')
        return 2

    # --- دریافت داده ---
    print()
    print(f"  دریافت کندل روزانه از {args.exchange} ...")
    try:
        ex = build_exchange(args.exchange)
        candles = ex.daily_candles(sig.pair, limit=400)
    except (ExchangeError, NetError, PermanentError) as e:
        print(f"  ⛔️ دریافت داده ناموفق: {e}")
        return 3

    first = datetime.fromtimestamp(candles[0].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    last = datetime.fromtimestamp(candles[-1].ts / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    print(f"  ✅ {len(candles)} کندل ({first} تا {last})")

    # --- ارزیابی ---
    res = evaluate_signal(candles, sig)
    lines = verdict(sig, res, args.fee, len(candles))

    print()
    for line in lines:
        print("  " + re.sub(r"</?b>", "", line))

    if args.json:
        out = {
            "signal": {"pair": sig.pair, "side": sig.side, "entry": sig.entry,
                       "stop": sig.stop, "target": sig.target},
            "result": {
                "outcome": res.outcome, "exit_price": res.exit_price,
                "r_multiple": res.r_multiple, "bars_held": res.bars_held,
                "days_held": res.days_held,
                "max_favorable_r": res.max_favorable_r,
                "max_adverse_r": res.max_adverse_r,
                "entry_ok": res.entry_ok, "detail": res.detail,
            },
            "candles_used": len(candles),
        }
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "output", "signal_eval.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f"\n  JSON ذخیره شد: {path}")

    print()
    print("=" * 80)
    print("  ⚠️ این ابزار تاریخ را بازپخش می‌کند، نه آینده را پیش‌بینی. یک سیگنال")
    print("     موفق در گذشته تضمین موفقیت بعدی نیست. برای قضاوت منصفانه،")
    print("     حداقل ۲۰ سیگنال از یک منبع را ارزیابی کنید.")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())
