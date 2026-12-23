# -*- coding: utf-8 -*-
"""
آزمون موتور اسکن کل بازار.

نکات حساسی که باید درست باشند:
  ۱. فیلتر مرحله‌ی اول نباید نماد معتبر را حذف کند و نه نماد بد را نگه دارد.
  ۲. دریافت موازی نباید کرش کند یا نتیجه را قاطی کند.
  ۳. امتیازدهی نباید از «سود گذشته» استفاده کند (overfitting).
  ۴. بودجه‌ی زمانی باید رعایت شود تا ربات قفل نکند.

اجرا: python -m tradebot.screentest
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.screener import (Candidate, CandleCache, fetch_parallel,
                               list_tradable, rank_candidates, score_plan,
                               watchlist)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


# ----------------------------------------------------------------------------


class FakeMarkets:
    """صرافی ساختگی با فهرست بازارهای متنوع."""

    def __init__(self, symbols):
        self._symbols = symbols

    def markets(self):
        return self._symbols


def mk(pair, base, quote, vol, price=1000.0, ch=1.0):
    return {pair: {
        "baseAsset": base, "quoteAsset": quote,
        "stats": {"lastPrice": str(price), "24h_quoteVolume": str(vol),
                  "24h_ch": ch},
    }}


def t_list_tradable():
    print("\n[۱] فیلتر مرحله‌ی اول (رایگان، بدون درخواست کندل)")
    syms = {}
    syms.update(mk("BTCTMN", "BTC", "TMN", 50e9))
    syms.update(mk("ETHTMN", "ETH", "TMN", 20e9))
    syms.update(mk("USDTTMN", "USDT", "TMN", 150e9))     # استیبل — باید حذف شود
    syms.update(mk("USDCTMN", "USDC", "TMN", 10e9))      # استیبل
    syms.update(mk("BTCUSDT", "BTC", "USDT", 90e9))      # ارز مظنه اشتباه
    syms.update(mk("PEPE3LTMN", "PEPE3L", "TMN", 5e9))   # اهرمی
    syms.update(mk("BULLTMN", "BULL", "TMN", 5e9))       # اهرمی
    syms.update(mk("SMALLTMN", "SMALL", "TMN", 1e6))     # حجم خیلی کم
    syms.update(mk("GOODTMN", "GOOD", "TMN", 2e9))
    syms.update(mk("LONGNAMETOKENTMN", "LONGNAMETOKEN", "TMN", 3e9))  # نام بلند

    ex = FakeMarkets(syms)
    out = list_tradable(ex, min_volume=0)
    pairs = [c.pair for c in out]
    check("نمادهای معتبر نگه داشته شدند",
          "BTCTMN" in pairs and "ETHTMN" in pairs and "GOODTMN" in pairs, str(pairs))
    check("استیبل‌کوین حذف شد", "USDTTMN" not in pairs and "USDCTMN" not in pairs,
          str(pairs))
    check("مظنه‌ی غیرتومانی حذف شد", "BTCUSDT" not in pairs)
    check("توکن اهرمی حذف شد",
          "PEPE3LTMN" not in pairs and "BULLTMN" not in pairs, str(pairs))
    check("نام دارایی بلند حذف شد", "LONGNAMETOKENTMN" not in pairs, str(pairs))
    check("مرتب‌سازی بر اساس حجم نزولی",
          pairs.index("BTCTMN") < pairs.index("ETHTMN") < pairs.index("GOODTMN"),
          str(pairs))

    # آستانه‌ی حجم
    out2 = list_tradable(ex, min_volume=10e9)
    pairs2 = [c.pair for c in out2]
    check("آستانه‌ی حجم اعمال می‌شود",
          "SMALLTMN" not in pairs2 and "GOODTMN" not in pairs2 and "BTCTMN" in pairs2,
          str(pairs2))

    # صرافی خراب نباید کرش کند
    class Boom:
        def markets(self):
            raise RuntimeError("انفجار")

    check("صرافی خراب -> فهرست خالی (بدون کرش)", list_tradable(Boom()) == [])

    class NoMarkets:
        def markets(self):
            return {}

    check("فهرست خالی -> خروجی خالی", list_tradable(NoMarkets()) == [])

    # قیمت و تغییر ۲۴ ساعته خوانده می‌شوند
    b = [c for c in out if c.pair == "BTCTMN"][0]
    check("قیمت خوانده شد", b.price == 1000.0, str(b.price))
    check("حجم خوانده شد", b.volume_24h == 50e9, str(b.volume_24h))
    check("تغییر ۲۴ ساعته خوانده شد", b.change_24h == 1.0, str(b.change_24h))


def t_parallel():
    print("\n[۲] دریافت موازی کندل")
    calls = []

    def fetch(pair):
        calls.append(pair)
        time.sleep(0.01)
        return f"candles-{pair}"

    pairs = [f"P{i}" for i in range(20)]
    t0 = time.time()
    res = fetch_parallel(pairs, fetch, workers=8, budget_seconds=30)
    el = time.time() - t0
    check("همه‌ی نمادها دریافت شدند", len(res) == 20, str(len(res)))
    check("نتیجه‌ها درست نگاشت شدند", res["P5"] == "candles-P5", str(res.get("P5")))
    check("هر نماد یک‌بار خوانده شد", len(calls) == 20, str(len(calls)))
    check("موازی سریع‌تر از ترتیبی است", el < 0.25, f"{el:.3f}s برای ۲۰ نماد")

    # خطا در یک نماد نباید بقیه را خراب کند
    def flaky(pair):
        if pair == "BAD":
            raise RuntimeError("خطای شبکه")
        return f"ok-{pair}"

    res2 = fetch_parallel(["A", "BAD", "C"], flaky, workers=4)
    check("خطای یک نماد بقیه را خراب نمی‌کند",
          res2.get("A") == "ok-A" and res2.get("C") == "ok-C", str(res2))
    check("نماد خطادار None می‌شود", res2.get("BAD") is None, str(res2.get("BAD")))

    # بودجه‌ی زمانی
    def slow(pair):
        time.sleep(0.5)
        return pair

    t0 = time.time()
    res3 = fetch_parallel([f"S{i}" for i in range(30)], slow, workers=2,
                          budget_seconds=0.6)
    el3 = time.time() - t0
    check("بودجه‌ی زمانی رعایت می‌شود", el3 < 3.0, f"{el3:.1f}s")
    check("با بودجه‌ی کم، بخشی از نتایج می‌آید", len(res3) > 0, str(len(res3)))

    # فهرست خالی
    check("فهرست خالی -> دیکشنری خالی", fetch_parallel([], fetch) == {})


def t_cache():
    print("\n[۳] کش کندل")
    c = CandleCache(ttl=60)
    check("قبل از ذخیره، None می‌دهد", c.get("X") is None)
    c.put("X", [1, 2, 3])
    check("بعد از ذخیره، مقدار را می‌دهد", c.get("X") == [1, 2, 3])
    check("کلید دیگر None است", c.get("Y") is None)
    st = c.stats()
    check("آمار کش درست است", st["hits"] == 1 and st["misses"] == 2, str(st))

    # انقضا
    c2 = CandleCache(ttl=30)
    c2.put("A", "v")
    c2._data["A"] = (time.time() - 100, "v")   # دستکاری زمان
    check("بعد از انقضا، None می‌دهد", c2.get("A") is None)


def t_scoring():
    print("\n[۴] امتیازدهی (بدون استفاده از سود گذشته)")
    import inspect
    src = inspect.getsource(score_plan)
    check("امتیازدهی از سود گذشته استفاده نمی‌کند",
          not any(k in src for k in ("backtest", "return_pct", "profit_factor")),
          "نباید overfitting باشد")
    check("امتیازدهی به نقدشوندگی نگاه می‌کند", "volume_24h" in src)
    check("امتیازدهی به نوسان نگاه می‌کند", "atr_pct" in src)

    class Plan:
        def __init__(self, conf, atr, rr, action="BUY"):
            self.confidence = conf
            self.atr_pct = atr
            self.rr = rr
            self.action = action

    big = Candidate(pair="BIG", volume_24h=100e9)
    small = Candidate(pair="SMALL", volume_24h=1e9)

    p = Plan(conf=80, atr=4.0, rr=2.0)
    s_big = score_plan(p, big, max_volume=100e9)
    s_small = score_plan(p, small, max_volume=100e9)
    check("نماد پرحجم امتیاز بالاتری می‌گیرد", s_big > s_small,
          f"{s_big} vs {s_small}")
    check("امتیاز بین ۰ و ۱۰۰ است", 0 <= s_big <= 100, str(s_big))

    # اطمینان بالاتر -> امتیاز بالاتر
    check("اطمینان بالاتر امتیاز بیشتری می‌دهد",
          score_plan(Plan(90, 4.0, 2.0), big, 100e9)
          > score_plan(Plan(40, 4.0, 2.0), big, 100e9))

    # نوسان ایده‌آل بیشتر از نوسان خیلی کم یا خیلی زیاد
    ideal = score_plan(Plan(80, 4.0, 2.0), big, 100e9)
    low = score_plan(Plan(80, 0.3, 2.0), big, 100e9)
    check("نوسان نزدیک ایده‌آل امتیاز بیشتری می‌گیرد", ideal > low,
          f"{ideal} vs {low}")

    # R:R پایین جریمه می‌شود
    check("R:R پایین امتیاز کمتری می‌گیرد",
          score_plan(Plan(80, 4.0, 1.0), big, 100e9)
          < score_plan(Plan(80, 4.0, 2.5), big, 100e9))

    # پلن None
    check("پلن None امتیاز صفر می‌دهد", score_plan(None, big, 100e9) == 0.0)
    # حجم صفر در بازار
    check("بازار بدون حجم کرش نمی‌کند",
          score_plan(Plan(80, 4.0, 2.0), big, max_volume=0) >= 0)


def t_ranking():
    print("\n[۵] رتبه‌بندی و انتخاب بهترین‌ها")

    class Plan:
        def __init__(self, action, blockers=None):
            self.action = action
            self.blockers = blockers or []
            self.confidence = 70

    c1 = Candidate(pair="A", plan=Plan("BUY"), score=50)
    c2 = Candidate(pair="B", plan=Plan("BUY"), score=90)
    c3 = Candidate(pair="C", plan=Plan("WAIT", ["روند نزولی"]), score=80)
    c4 = Candidate(pair="D", plan=None, score=0)

    ranked = rank_candidates([c1, c2, c3, c4])
    check("فقط آماده‌های ورود برمی‌گردند", len(ranked) == 2, str([c.pair for c in ranked]))
    check("بالاترین امتیاز اول می‌آید", ranked[0].pair == "B",
          str([c.pair for c in ranked]))

    w = watchlist([c1, c2, c3, c4], limit=2)
    check("لیست تماشا فقط غیرآماده‌ها را دارد", all(c.pair != "B" for c in w),
          str([c.pair for c in w]))
    check("کمترین مانع اول می‌آید", w[0].pair == "C", str([c.pair for c in w]))

    check("فهرست خالی کرش نمی‌کند", rank_candidates([]) == [])
    check("لیست تماشای خالی کرش نمی‌کند", watchlist([]) == [])


def t_candidate():
    print("\n[۶] ساختار Candidate")
    c = Candidate(pair="BTCTMN", base="BTC", quote="TMN", price=1000.0,
                  volume_24h=5e9, change_24h=2.5)
    r = c.to_row()
    check("to_row همه‌ی کلیدها را دارد",
          set(r) >= {"pair", "base", "price", "volume_24h", "change_24h", "score"},
          str(set(r)))
    check("to_row قابل سریالایز است", "BTCTMN" in str(r))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون موتور اسکن کل بازار")
    print("=" * 78)
    for fn in (t_list_tradable, t_parallel, t_cache, t_scoring,
               t_ranking, t_candidate):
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
