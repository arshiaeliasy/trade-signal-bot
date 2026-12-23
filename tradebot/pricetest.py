# -*- coding: utf-8 -*-
"""
آزمون تازگی قیمت.

می‌خواهیم مطمئن شویم:
  ۱. قیمت هرگز از کشِ کهنه برگردانده نمی‌شود.
  ۲. اگر شبکه قطع شود، آخرین قیمت با «سن واقعی» برگردانده می‌شود (نه پنهان).
  ۳. کش تعداد درخواست‌ها را کم می‌کند (به API فشار نمی‌آورد).

اجرا: python -m tradebot.pricetest
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.pricefeed import PriceFeed, PriceQuote, freshness_line

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


class FakeClock:
    """
    ساعت ساختگی — تست‌ها را قطعی می‌کند.

    چرا لازم است؟ با `time.sleep` واقعی، نوسان زمان‌بندی سیستم باعث
    شکست تصادفی تست می‌شود (مثلاً ۰.۲۵ ثانیه واقعاً ۰.۱۹ ثانیه شود).
    با ساعت ساختگی، «گذشت زمان» را خودمان تعیین می‌کنیم.
    """

    def __init__(self, t0: float = 1_000_000.0):
        self.t = t0

    def __call__(self) -> float:
        return self.t

    def advance(self, sec: float) -> None:
        self.t += sec


class Counter:
    """شمارنده‌ی فراخوانی، برای سنجش کش."""

    def __init__(self, price=100.0, fail=False, seq=None):
        self.n = 0
        self.price = price
        self.fail = fail
        self.seq = list(seq) if seq else None

    def __call__(self, symbol):
        self.n += 1
        if self.fail:
            return None
        if self.seq:
            return self.seq.pop(0) if self.seq else self.price
        return self.price


def t_basic():
    print("\n[۱] خواندن پایه و برچسب سن")
    clk = FakeClock()
    f = PriceFeed(ttl=15, clock=clk)
    c = Counter(100.0)
    q = f.get("BTCTMN", c)
    check("قیمت خوانده شد", q is not None and q.price == 100.0)
    check("منبع قیمت مشخص است", q.source == "orderbook", q.source)
    check("سن قیمت صفر است", f.age("BTCTMN") == 0.0, str(f.age("BTCTMN")))
    check("متن سن «همین حالا» است", f.age_text("BTCTMN") == "همین حالا",
          f.age_text("BTCTMN"))
    check("یک‌بار از شبکه خوانده شد", c.n == 1, str(c.n))


def t_cache():
    print("\n[۲] کش کوتاه‌مدت (کاهش فشار روی API)")
    clk = FakeClock()
    f = PriceFeed(ttl=5, clock=clk)
    c = Counter(100.0)
    for _ in range(10):
        f.get("BTCTMN", c)
    check("۱۰ خواندن متوالی = ۱ درخواست شبکه", c.n == 1, str(c.n))
    check("۱۰ بار خواندن ثبت شد", f.stats()["reads"] == 10)

    # بعد از انقضای کش باید دوباره بخواند
    f2 = PriceFeed(ttl=5, clock=clk)
    c2 = Counter(100.0)
    f2.get("BTCTMN", c2)
    clk.advance(6)           # از TTL گذشت
    f2.get("BTCTMN", c2)
    check("بعد از انقضای TTL دوباره از شبکه خوانده شد", c2.n == 2, str(c2.n))

    # قبل از انقضا نباید دوباره بخواند
    clk.advance(4)
    f2.get("BTCTMN", c2)
    check("قبل از انقضای TTL از کش خوانده شد", c2.n == 2, str(c2.n))

    # force باید کش را نادیده بگیرد
    f3 = PriceFeed(ttl=60, clock=clk)
    c3 = Counter(100.0)
    f3.get("BTCTMN", c3)
    f3.get("BTCTMN", c3, force=True)
    check("force=True کش را نادیده می‌گیرد", c3.n == 2, str(c3.n))


def t_freshness():
    print("\n[۳] تضمین تازگی — قیمت عوض می‌شود")
    clk = FakeClock()
    f = PriceFeed(ttl=5, clock=clk)
    c = Counter(seq=[100.0, 200.0, 300.0])
    a = f.get("BTCTMN", c)
    clk.advance(6)
    b = f.get("BTCTMN", c)
    clk.advance(6)
    d = f.get("BTCTMN", c)
    check("قیمت اول", a.price == 100.0, str(a.price))
    check("قیمت دوم تازه است (نه کش)", b.price == 200.0, str(b.price))
    check("قیمت سوم تازه است", d.price == 300.0, str(d.price))
    check("سه‌بار از شبکه خوانده شد", c.n == 3, str(c.n))


def t_failure():
    print("\n[۴] قطعی شبکه — نباید قیمت غلط بدهد")
    clk = FakeClock()
    f = PriceFeed(ttl=5, clock=clk)
    good = Counter(150.0)
    q1 = f.get("BTCTMN", good)
    check("قیمت اولیه گرفته شد", q1.price == 150.0)

    clk.advance(30)          # قیمت قدیمی شده
    bad = Counter(fail=True)
    q2 = f.get("BTCTMN", bad)
    check("در قطعی شبکه، آخرین قیمت برگردانده می‌شود", q2 is not None and q2.price == 150.0)
    check("ولی سن واقعی‌اش نشان داده می‌شود", (f.age("BTCTMN") or 0) >= 30.0,
          str(f.age("BTCTMN")))
    check("شکست ثبت شد", f.stats()["failures"] == 1, str(f.stats()))

    # اگر هرگز قیمتی نداشته باشیم
    f2 = PriceFeed(ttl=5, clock=clk)
    q3 = f2.get("NOPE", Counter(fail=True))
    check("بدون قیمت قبلی، None برمی‌گردد (نه صفر)", q3 is None, str(q3))

    def boom(_s):
        raise RuntimeError("انفجار")
    q4 = f2.get("X", boom)
    check("استثنا در fetch باعث کرش نمی‌شود", q4 is None)


def t_stale_detection():
    print("\n[۵] تشخیص قیمت کهنه")
    clk = FakeClock()
    f = PriceFeed(ttl=5, stale_after=60, clock=clk)
    c = Counter(100.0)
    f.get("BTCTMN", c)
    check("قیمت تازه، کهنه نیست", not f.is_stale("BTCTMN"))
    clk.advance(59)
    check("در آستانه‌ی ۶۰ ثانیه هنوز کهنه نیست", not f.is_stale("BTCTMN"))
    clk.advance(2)
    check("بعد از عبور از حد، کهنه اعلام می‌شود", f.is_stale("BTCTMN"))
    check("نماد ناشناخته کهنه حساب می‌شود", f.is_stale("UNKNOWN"))


def t_freshness_line():
    print("\n[۶] متن تازگی برای پیام")
    now = 1_000_000.0
    fresh = [PriceQuote("A", 1.0, now - 5), PriceQuote("B", 2.0, now - 20)]
    line = freshness_line(fresh, stale_after=120, now=now)
    check("متن تازگی ساخته شد", "ثانیه پیش" in line, line)
    check("علامت تازه دارد", "✅" in line, line)

    old = [PriceQuote("A", 1.0, now - 600)]
    line2 = freshness_line(old, stale_after=120, now=now)
    check("قیمت کهنه هشدار می‌گیرد", "⚠️" in line2, line2)
    check("متن دقیقه را نشان می‌دهد", "دقیقه" in line2, line2)

    check("بدون قیمت، پیام مناسب", "خوانده نشد" in freshness_line([None, None]))
    check("لیست خالی کرش نمی‌کند", bool(freshness_line([])))


def t_invalidate():
    print("\n[۷] باطل‌کردن کش")
    clk = FakeClock()
    f = PriceFeed(ttl=60, clock=clk)
    c = Counter(100.0)
    f.get("BTCTMN", c)
    f.invalidate("BTCTMN")
    f.get("BTCTMN", c)
    check("بعد از invalidate، دوباره خوانده شد", c.n == 2, str(c.n))

    f.get("ETH", c)
    f.invalidate()
    n_before = c.n
    f.get("BTCTMN", c)
    f.get("ETH", c)
    check("invalidate کلی همه را پاک می‌کند", c.n == n_before + 2, str(c.n))


def t_multiple_symbols():
    print("\n[۸] چند نماد همزمان")
    clk = FakeClock()
    f = PriceFeed(ttl=60, clock=clk)
    prices = {"BTCTMN": 100.0, "ETHTMN": 200.0, "SOLTMN": 300.0}
    calls = {"n": 0}

    def fetch(sym):
        calls["n"] += 1
        return prices.get(sym)

    out = f.get_many(list(prices), fetch)
    check("همه‌ی نمادها آمدند", len(out) == 3, str(len(out)))
    check("قیمت‌ها درست‌اند", out["ETHTMN"].price == 200.0)
    check("سه‌بار شبکه خوانده شد", calls["n"] == 3, str(calls["n"]))

    out2 = f.get_many(list(prices), fetch)
    check("بار دوم از کش آمد", calls["n"] == 3, str(calls["n"]))

    out3 = f.get_many(list(prices), fetch, force=True)
    check("force همه را تازه می‌کند", calls["n"] == 6, str(calls["n"]))

    out4 = f.get_many(["BTCTMN", "NOPE"], fetch)
    check("نماد ناموجود None می‌دهد", out4["NOPE"] is None)


def t_age_text():
    print("\n[۹] متن سن در بازه‌های مختلف")
    from tradebot.pricefeed import age_text
    check("کمتر از ۵ ثانیه", age_text(2) == "همین حالا", age_text(2))
    check("ثانیه", "ثانیه" in age_text(45), age_text(45))
    check("دقیقه", "دقیقه" in age_text(300), age_text(300))
    check("ساعت", "ساعت" in age_text(7200), age_text(7200))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون تازگی قیمت")
    print("=" * 78)
    for fn in (t_basic, t_cache, t_freshness, t_failure, t_stale_detection,
               t_freshness_line, t_invalidate, t_multiple_symbols):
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
