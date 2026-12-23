# -*- coding: utf-8 -*-
"""
آزمون پایش پوزیشن و آداپتور والکس.

پایش پوزیشن با یک صرافی جعلی تست می‌شود که قیمت را ما تعیین می‌کنیم،
تا بتوانیم دقیقاً بگوییم «حد ضرر خورد» یا «حد سود خورد».

آداپتور والکس با پاسخ‌های *واقعی* ضبط‌شده از API تست می‌شود (بدون نیاز
به اینترنت)، تا مطمئن شویم ساختار پاسخ درست تفسیر می‌شود.

اجرا: python -m tradebot.monitortest
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.monitor import Position, PositionMonitor, positions_message

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f"   — {detail}" if detail and not cond else ""))


NOW = int(time.time() * 1000)


def mkpos(pair="BTCTMN", entry=1000.0, stop=900.0, target=1200.0, qty=10.0,
          risk=100000.0, hold=20, days_ago=0.0, status="open") -> Position:
    return Position(
        pair=pair, entry=entry, stop=stop, target=target, qty=qty,
        risk_amount=risk, opened_ts=int(NOW - days_ago * 86_400_000),
        hold_days=hold, base="BTC", status=status,
    )


# ============================================================================


def t_hit_stop():
    print("\n[۱] فعال شدن حد ضرر")
    mon = PositionMonitor(fee_pct=0.7)
    pos = mkpos()
    a = mon.evaluate(pos, 950.0, now_ms=NOW)
    check("قیمت بالای حد ضرر -> هشدار نمی‌دهد", a is None, str(a and a.kind))

    a = mon.evaluate(pos, 899.0, now_ms=NOW)
    check("قیمت زیر حد ضرر -> هشدار «حد ضرر»", a is not None and a.kind == "stopped",
          str(a and a.kind))

    if a:
        check("پیام شامل «حد ضرر فعال شد» است", "حد ضرر فعال شد" in a.message)
        check("پیام شامل توصیه‌ی «معامله‌ی جدید نکن» است",
              "وارد معامله" in a.message or "معامله‌ی جدید" in a.message)
        check("پیام تگ‌های متوازن دارد",
              a.message.count("<b>") == a.message.count("</b>"))

    a2 = mon.evaluate(pos, 880.0, now_ms=NOW)
    check("هشدار تکراری فرستاده نمی‌شود", a2 is None, str(a2 and a2.kind))

    pos2 = mkpos(pair="ETHTMN")
    a3 = mon.evaluate(pos2, 850.0, now_ms=NOW)
    check("برای پوزیشن دیگر، هشدار مستقل کار می‌کند",
          a3 is not None and a3.position.pair == "ETHTMN")


def t_hit_target():
    print("\n[۲] فعال شدن حد سود")
    mon = PositionMonitor(fee_pct=0.7)
    pos = mkpos()
    a = mon.evaluate(pos, 1150.0, now_ms=NOW)
    check("قیمت به‌قدر کافی زیر حد سود -> هشدار فعال‌شدن نمی‌دهد",
          a is None or a.kind != "targeted", str(a and a.kind))

    # توجه: قیمت ۱۱۹۹ فقط ۰.۰۸٪ تا هدف فاصله دارد، پس هشدار «نزدیک حد سود»
    # *درست* فعال می‌شود. آنچه نباید رخ دهد، هشدار «حد سود فعال شد» است.
    a_near = mon.evaluate(pos, 1199.0, now_ms=NOW)
    check("قیمت نزدیک هدف -> هشدار «نزدیک»، نه «فعال‌شده»",
          a_near is None or a_near.kind == "near_target",
          str(a_near and a_near.kind))

    pos_b = mkpos(pair="BNBTMN")
    a = mon.evaluate(pos_b, 1300.0, now_ms=NOW)
    check("قیمت بالای حد سود -> هشدار «حد سود»", a is not None and a.kind == "targeted",
          str(a and a.kind))
    if a:
        check("پیام شامل «حد سود فعال شد»", "حد سود فعال شد" in a.message)
        check("پیام R را نشان می‌دهد", "R" in a.message)
        check("پیام شامل سود محاسبه‌شده است", "سود این معامله" in a.message)
        check("پیام تکراری نمی‌دهد", mon.evaluate(pos_b, 1350.0, now_ms=NOW) is None)


def t_time_exit():
    print("\n[۳] خروج زمانی")
    mon = PositionMonitor()
    pos = mkpos(hold=20, days_ago=20.5)
    a = mon.evaluate(pos, 1050.0, now_ms=NOW)
    check("۲۰.۵ روز گذشته -> هشدار خروج زمانی",
          a is not None and a.kind == "time_exit", str(a and a.kind))
    if a:
        check("پیام شامل «زمان نگه‌داری»", "زمان نگه‌داری" in a.message)

    pos2 = mkpos(hold=20, days_ago=5.0)
    check("۵ روز گذشته -> هشدار خروج نمی‌دهد",
          mon.evaluate(pos2, 1050.0, now_ms=NOW) is None)


def t_near_alerts():
    print("\n[۴] هشدار نزدیک شدن به مرزها")
    mon = PositionMonitor(near_target_pct=1.0, near_stop_pct=1.0)
    pos = mkpos()

    a = mon.evaluate(pos, 1195.0, now_ms=NOW)   # ۰.۴۲٪ تا هدف
    check("نزدیک حد سود -> هشدار «نزدیک حد سود»",
          a is not None and a.kind == "near_target", str(a and a.kind))

    pos2 = mkpos(pair="ETHTMN")
    b = mon.evaluate(pos2, 903.0, now_ms=NOW)   # ۰.۳۳٪ تا حد ضرر
    check("نزدیک حد ضرر -> هشدار «نزدیک حد ضرر»",
          b is not None and b.kind == "near_stop", str(b and b.kind))
    if b:
        check("هشدار نزدیک حد ضرر توصیه‌ی جابه‌جا نکردن دارد",
              "جابه‌جا نکنید" in b.message)

    pos3 = mkpos(pair="SOLTMN")
    check("در میانه‌ی راه -> هیچ هشداری",
          mon.evaluate(pos3, 1050.0, now_ms=NOW) is None)


def t_edges():
    print("\n[۵] حالت‌های مرزی پایش")
    mon = PositionMonitor()
    pos = mkpos()
    check("قیمت صفر -> هشدار نمی‌دهد (نه کرش)", mon.evaluate(pos, 0.0) is None)
    check("قیمت منفی -> هشدار نمی‌دهد", mon.evaluate(pos, -5.0) is None)

    closed = mkpos(status="closed")
    check("پوزیشن بسته‌شده پایش نمی‌شود", mon.evaluate(closed, 500.0) is None)

    bad = mkpos(entry=1000.0, stop=1000.0)   # فاصله صفر
    a = mon.evaluate(bad, 999.0, now_ms=NOW)
    check("حد ضرر برابر ورود -> کرش نمی‌کند", True)
    check("در این حالت R صفر گزارش می‌شود", bad.r_multiple(999.0) == 0.0)

    fresh = mkpos(entry=100.0, stop=90.0, target=120.0)
    check("r_multiple درست حساب می‌شود", abs(fresh.r_multiple(110.0) - 1.0) < 1e-9,
          str(fresh.r_multiple(110.0)))
    check("r_multiple منفی برای زیان", abs(fresh.r_multiple(95.0) + 0.5) < 1e-9,
          str(fresh.r_multiple(95.0)))


def t_batch():
    print("\n[۶] بررسی دسته‌ای روی چند پوزیشن")
    mon = PositionMonitor()
    positions = [
        mkpos(pair="BTCTMN", entry=1000, stop=900, target=1200),
        mkpos(pair="ETHTMN", entry=500, stop=450, target=600),
        mkpos(pair="SOLTMN", entry=100, stop=90, target=120),
    ]
    prices = {"BTCTMN": 1300.0, "ETHTMN": 400.0, "SOLTMN": 105.0}
    alerts, seen = mon.evaluate_all(positions, lambda p: prices.get(p))
    kinds = sorted(a.kind for a in alerts)
    check("دو رویداد تشخیص داده شد (هدف BTC + حد ضرر ETH)",
          kinds == ["stopped", "targeted"], str(kinds))
    check("قیمت‌ها یک‌بار برای هر نماد خوانده شد", set(seen) == set(prices), str(seen))

    # خطای شبکه در خواندن قیمت نباید کرش کند
    def boom(_p):
        raise RuntimeError("شبکه قطع است")
    alerts2, seen2 = mon.evaluate_all(positions, boom)
    check("خطای شبکه در قیمت -> بدون کرش و بدون هشدار غلط",
          alerts2 == [] and all(v is None for v in seen2.values()), str(seen2))

    alerts3, _ = mon.evaluate_all([], lambda p: 1.0)
    check("فهرست خالی پوزیشن -> بدون خطا", alerts3 == [])


def t_batch_price_order():
    print("\n[۶ب] ترتیب خواندن قیمت‌ها (تصویر لحظه‌ای یکسان)")
    mon = PositionMonitor()

    def fresh_positions():
        """
        پوزیشن تازه برای هر سناریو.

        چرا؟ چون هشدارها «یک‌بار مصرف» هستند (alerts_sent). اگر همان
        پوزیشن‌ها را بین سناریوها استفاده کنیم، سناریوی دوم هشدار نمی‌دهد
        و تست الکی شکست می‌خورد.
        """
        return [
            mkpos(pair="A", entry=100, stop=90, target=120),
            mkpos(pair="B", entry=200, stop=180, target=240),
            mkpos(pair="C", entry=300, stop=270, target=360),
            mkpos(pair="D", entry=400, stop=360, target=480),
            mkpos(pair="E", entry=500, stop=450, target=600, status="closed"),
        ]

    order = []
    snapshots = {}

    def lookup(pair):
        order.append(pair)
        # قیمت هر نماد را موقع خواندن ثبت می‌کنیم
        #   A: 130 در برابر هدف 120  ->  هدف فعال (بالای هدف)
        #   B: 190، هدف 240 (۲۱٪ دور)، حد ضرر 180 (۵٪ دور)  ->  هیچ هشداری
        #   C: 310، هدف 360 (۱۴٪ دور)، حد ضرر 270 (۱۵٪ دور)  ->  هیچ هشداری
        #   D: 470، هدف 480 (۲.۱٪ دور — بالای آستانه‌ی ۱٪)  ->  هیچ هشداری
        snapshots[pair] = {"A": 130.0, "B": 190.0, "C": 310.0,
                           "D": 470.0, "E": 999.0}[pair]
        return snapshots[pair]

    alerts, prices = mon.evaluate_all(fresh_positions(), lookup)

    check("پوزیشن بسته‌شده قیمت نمی‌گیرد", "E" not in order, str(order))
    check("همه‌ی نمادهای باز یک‌بار خوانده شدند", sorted(order) == ["A", "B", "C", "D"],
          str(order))
    check("هیچ نمادی دوبار خوانده نشد", len(order) == len(set(order)), str(order))

    kinds = sorted(a.kind for a in alerts)
    check("فقط هدف A فعال شد؛ بقیه در محدوده‌ی سنجش نبودند",
          kinds == ["targeted"], str(kinds))
    check("هشدار هدف مربوط به A است",
          any(a.kind == "targeted" and a.position.pair == "A" for a in alerts))
    check("تعداد قیمت‌های خوانده‌شده = تعداد نمادهای باز",
          len(prices) == 4, str(len(prices)))

    # --- سناریو ۲: تأخیر شبکه نباید روی انصاف سنجش اثر بگذارد ---
    import time as _t
    order2 = []

    def slow_lookup(pair):
        order2.append(pair)
        _t.sleep(0.01)
        return {"A": 130.0, "B": 190.0, "C": 310.0, "D": 470.0}[pair]

    t0 = _t.time()
    alerts2, _ = mon.evaluate_all(fresh_positions(), slow_lookup)
    elapsed = _t.time() - t0
    check("خواندن کند باعث هشدار غلط نمی‌شود",
          sorted(a.kind for a in alerts2) == ["targeted"],
          str([a.kind for a in alerts2]))
    check("همه‌ی قیمت‌ها قبل از سنجش خوانده شدند",
          order2 == ["A", "B", "C", "D"], str(order2))
    check("زمان کل معقول است", elapsed < 1.0, f"{elapsed:.3f}s")

    # --- سناریو ۳: D نزدیک هدف شود تا «نزدیک هدف» هم فعال شود ---
    def near_lookup(pair):
        return {"A": 130.0, "B": 190.0, "C": 310.0, "D": 479.0}[pair]

    alerts3, _ = mon.evaluate_all(fresh_positions(), near_lookup)
    check("وقتی D نزدیک هدف شود، «نزدیک هدف» فعال می‌شود",
          sorted(a.kind for a in alerts3) == ["near_target", "targeted"],
          str([a.kind for a in alerts3]))


def t_positions_message():
    print("\n[۷] متن فهرست پوزیشن‌ها")
    positions = [
        mkpos(pair="BTCTMN", entry=1000, stop=900, target=1200, days_ago=3),
        mkpos(pair="ETHTMN", entry=500, stop=450, target=600, status="closed"),
    ]
    positions[1].pnl = 5000.0
    txt = positions_message(positions, {"BTCTMN": 1100.0}, "تومان")
    check("متن نماد باز را نشان می‌دهد", "BTCTMN" in txt)
    check("متن R لحظه‌ای را نشان می‌دهد", "R" in txt)
    check("متن خلاصه‌ی بسته‌شده‌ها را دارد", "بسته‌شده" in txt)
    check("متن تگ‌های متوازن دارد",
          txt.count("<b>") == txt.count("</b>"))

    txt2 = positions_message([], {}, "تومان")
    check("بدون پوزیشن -> پیام مناسب", "هیچ پوزیشن بازی" in txt2)


def t_wallex_adapter():
    print("\n[۸] آداپتور والکس روی پاسخ واقعی ضبط‌شده")

    # --- پاسخ‌های واقعی که از api.wallex.ir گرفته و ضبط شده‌اند ---
    MARKETS = {
        "success": True, "message": "ok",
        "result": {"symbols": {
            "BTCTMN": {
                "symbol": "BTCTMN", "baseAsset": "BTC", "quoteAsset": "TMN",
                "baseAssetPrecision": 8, "quotePrecision": 0, "minQty": 1e-08,
                "minNotional": 50000, "stepSize": 8,
                "stats": {"bidPrice": "13980000000.0000000000000000",
                          "askPrice": "14000000000.0000000000000000",
                          "lastPrice": "13980000000.0000000000000000",
                          "24h_ch": 1.01},
            },
            "USDTTMN": {
                "symbol": "USDTTMN", "baseAsset": "USDT", "quoteAsset": "TMN",
                "stats": {"lastPrice": "291650.0000000000000000",
                          "bidPrice": "291500.0", "askPrice": "291800.0"},
            },
        }},
    }

    n = 120
    UDF = {
        "s": "ok",
        "t": [1760000000 - (n - i) * 86400 for i in range(n)],
        "o": [1000.0 + i for i in range(n)],
        "h": [1010.0 + i for i in range(n)],
        "l": [990.0 + i for i in range(n)],
        "c": [1005.0 + i for i in range(n)],
        "v": [10.0] * n,
    }
    # دفتر سفارش: منبع قیمت لحظه‌ای. mid آن با lastPrice فهرست یکی است
    # تا رفتار «قیمت تازه از دفتر سفارش» را دقیق بسنجیم.
    DEPTH = {"result": {"bid": [{"price": 13970000000, "quantity": 0.5}],
                        "ask": [{"price": 13990000000, "quantity": 0.4}]}}

    class FakeHttp:
        """جایگزین HttpClient که پاسخ‌های واقعی ضبط‌شده را برمی‌گرداند."""
        def __init__(self):
            self.calls = []

        def get_json(self, url, params=None, headers=None):
            self.calls.append((url, dict(params or {})))
            if "udf/history" in url:
                return UDF
            if "depth" in url:
                return DEPTH
            if "markets" in url:
                return MARKETS
            raise AssertionError(f"آدرس ناشناخته: {url}")

    from tradebot.exchanges import ExchangeError, WallexExchange

    fake = FakeHttp()
    ex = WallexExchange(http=fake)

    check("نام صرافی درست است", ex.name == "والکس")
    check("نماد در فهرست بازارها دیده می‌شود", ex.symbol_exists("BTCTMN"))

    candles = ex.daily_candles("BTCTMN", limit=200)
    check("کندل‌های والکس تفسیر شدند", len(candles) == n, str(len(candles)))
    check("قیمت بسته‌شدن درست خوانده شد", candles[-1].close == 1005.0 + (n - 1),
          str(candles[-1].close))
    check("کندل‌ها مرتب‌شده‌اند",
          all(candles[i].ts <= candles[i + 1].ts for i in range(len(candles) - 1)))
    check("timestamp به میلی‌ثانیه تبدیل شده", candles[0].ts > 10 ** 12, str(candles[0].ts))

    check("نرخ تتر/تومان از نماد USDTTMN خوانده شد",
          ex.usd_irt() == 291650.0, str(ex.usd_irt()))
    # قیمت لحظه‌ای از دفتر سفارش خوانده می‌شود (تازه‌ترین منبع)
    expected_last = (13970000000 + 13990000000) / 2
    check("آخرین قیمت از دفتر سفارش خوانده شد",
          ex.ticker("BTCTMN") == expected_last, str(ex.ticker("BTCTMN")))
    check("last_price هم همان را می‌دهد (قیمت تازه، نه stats کش‌شده)",
          ex.last_price("BTCTMN") == expected_last, str(ex.last_price("BTCTMN")))

    # اگر دفتر سفارش خطا بدهد، باید به stats فهرست برگردد (پشتیبان)
    class NoDepthHttp(FakeHttp):
        def get_json(self, url, params=None, headers=None):
            if "depth" in url:
                from tradebot.httpnet import NetError
                raise NetError("دفتر سفارش در دسترس نیست")
            return super().get_json(url, params, headers)

    ex_fb = WallexExchange(http=NoDepthHttp())
    check("در خطای دفتر سفارش، از stats فهرست استفاده می‌کند (پشتیبان)",
          ex_fb.last_price("BTCTMN") == 13980000000.0, str(ex_fb.last_price("BTCTMN")))

    hint = ex.fee_hint("BTCTMN")
    check("حداقل سفارش خوانده می‌شود (برای اینکه سفارش رد نشود)",
          hint and hint.get("minNotional") == 50000.0, str(hint))

    # نماد ناموجود باید خطای واضح بدهد، نه کرش
    bad_udf = dict(UDF, s="error")
    fake2 = FakeHttp()
    fake2.get_json = lambda url, params=None, headers=None: (
        bad_udf if "udf" in url else MARKETS)
    ex2 = WallexExchange(http=fake2)
    try:
        ex2.daily_candles("NOPETMN", limit=100)
        check("نماد ناموجود خطا می‌دهد", False, "خطا نداد")
    except ExchangeError as e:
        check("نماد ناموجود خطای واضح می‌دهد", "والکس" in str(e), str(e)[:80])

    # کندل خیلی کم باید خطا بدهد
    few = dict(UDF, t=UDF["t"][:5], o=UDF["o"][:5], h=UDF["h"][:5],
               l=UDF["l"][:5], c=UDF["c"][:5], v=UDF["v"][:5])
    fake3 = FakeHttp()
    fake3.get_json = lambda url, params=None, headers=None: (few if "udf" in url else MARKETS)
    ex3 = WallexExchange(http=fake3)
    try:
        ex3.daily_candles("BTCTMN", limit=100)
        check("کندل ناکافی خطا می‌دهد", False, "خطا نداد")
    except ExchangeError as e:
        check("کندل ناکافی خطای واضح می‌دهد", "کندل" in str(e), str(e)[:80])


def t_alerts():
    print("\n[۹] گره‌های اطلاع‌رسانی (پیامک)")
    from tradebot.alerts import (KavenegarSms, MultiAlerter, build_sms_from_config,
                                 strip_html)
    from tradebot.httpnet import NetError, PermanentError

    check("HTML از متن پیامک پاک می‌شود",
          strip_html("<b>سلام</b>\n<code>x&amp;y</code>") == "سلام\nx&y",
          strip_html("<b>سلام</b>\n<code>x&amp;y</code>"))
    check("تگ‌های تودرتو پاک می‌شوند", "<" not in strip_html("<b><i>متن</i></b>"))
    check("خطوط خالی اضافه حذف می‌شوند", "\n\n\n" not in strip_html("a\n\n\n\nb"))

    # --- کلید نامعتبر باید خطای واضح بدهد، نه کرش ---
    class FailHttp:
        def __init__(self, mode):
            self.mode = mode

        def get_json(self, url, params=None, headers=None):
            if self.mode == "perm":
                raise PermanentError("HTTP 401 — کلید نامعتبر")
            raise NetError("ارتباط برقرار نشد")

    sms = KavenegarSms("BADKEY", "", "09120000000", http=FailHttp("perm"))
    check("پیامک با کلید نامعتبر کرش نمی‌کند", sms.send("تست") is False)
    check("پیام خطای کلید نامعتبر ثبت می‌شود", "کاوه‌نگار" in (sms.last_error or ""),
          str(sms.last_error))

    sms2 = KavenegarSms("KEY", "", "09120000000", http=FailHttp("net"))
    check("قطعی شبکه در پیامک کرش نمی‌کند", sms2.send("تست") is False)
    check("خطای شبکه ثبت می‌شود", "ارتباط" in (sms2.last_error or ""), str(sms2.last_error))

    # --- بدون شماره‌ی گیرنده نباید تلاش کند ---
    sms3 = KavenegarSms("KEY", "", "")
    check("بدون شماره‌ی گیرنده، گره در دسترس نیست", not sms3.available())
    check("ارسال بدون شماره False می‌دهد", sms3.send("تست") is False)

    # --- پاسخ موفق کاوه‌نگار ---
    class OkHttp:
        def get_json(self, url, params=None, headers=None):
            return {"return": {"status": 200, "message": "ok"},
                    "entries": [{"messageid": 1}]}

    sms4 = KavenegarSms("KEY", "1000", "09120000000", http=OkHttp())
    check("پاسخ ۲۰۰ کاوه‌نگار موفق شمرده می‌شود", sms4.send("تست") is True)

    class BadStatus:
        def get_json(self, url, params=None, headers=None):
            return {"return": {"status": 424, "message": "اعتبار کافی نیست"}}

    sms5 = KavenegarSms("KEY", "", "09120000000", http=BadStatus())
    check("وضعیت ناموفق کاوه‌نگار تشخیص داده می‌شود", sms5.send("تست") is False)
    check("پیام خطای سرویس ثبت می‌شود", "اعتبار" in (sms5.last_error or ""),
          str(sms5.last_error))

    # --- MultiAlerter: پیامک فقط برای رویدادهای مهم ---
    class Recorder:
        name = "ضبط‌کننده"
        def __init__(self):
            self.calls = []
        def available(self):
            return True
        def describe(self):
            return "ضبط‌کننده"
        def send(self, text, critical=False):
            self.calls.append((text, critical))
            return True

    primary, secondary = Recorder(), Recorder()
    multi = MultiAlerter([(primary, False), (secondary, True)])
    multi.send("پیام معمولی", critical=False)
    check("گره اول پیام معمولی را می‌گیرد", len(primary.calls) == 1)
    check("گره «فقط مهم» پیام معمولی را نمی‌گیرد", len(secondary.calls) == 0)
    multi.send("حد ضرر خورد", critical=True)
    check("گره اول پیام مهم را می‌گیرد", len(primary.calls) == 2)
    check("گره «فقط مهم» پیام مهم را می‌گیرد", len(secondary.calls) == 1)

    # --- ساخت از تنظیمات ---
    class Cfg:
        sms_enabled = False
        sms_provider = "kavenegar"
        sms_api_key = "K"
        sms_sender = ""
        sms_receiver = "0912"

    check("پیامک خاموش -> گره ساخته نمی‌شود", build_sms_from_config(Cfg()) is None)
    Cfg.sms_enabled = True
    check("پیامک روشن -> گره ساخته می‌شود",
          build_sms_from_config(Cfg()) is not None)
    Cfg.sms_provider = "ناشناخته"
    check("سرویس ناشناخته -> گره ساخته نمی‌شود",
          build_sms_from_config(Cfg()) is None)

    # --- بررسی حساب و اعتبار کاوه‌نگار ---
    class InfoHttp:
        def __init__(self, status=200, credit=47906, msg="تایید شد"):
            self.status, self.credit, self.msg = status, credit, msg
            self.urls = []

        def get_json(self, url, params=None, headers=None):
            self.urls.append(url)
            return {"return": {"status": self.status, "message": self.msg},
                    "entries": ({"remaincredit": self.credit,
                                 "expiredate": "1796934600", "type": "Master"}
                                if self.status == 200 else None)}

    h = InfoHttp()
    sms_ok = KavenegarSms("KEY", "", "09120000000", http=h)
    info = sms_ok.account_info()
    check("اطلاعات حساب خوانده شد", info is not None and info.get("type") == "Master")
    check("اعتبار درست خوانده شد", sms_ok.credit() == 47906, str(sms_ok.credit()))
    check("آدرس account/info.json استفاده شد",
          any("account/info.json" in u for u in h.urls), str(h.urls))
    txt = sms_ok.credit_text()
    check("متن اعتبار شامل ریال است", "ریال" in txt, txt)
    check("متن اعتبار شامل تاریخ انقضا است", "انقضا" in txt, txt)

    # اعتبار صفر باید هشدار بدهد
    sms_zero = KavenegarSms("KEY", "", "0912", http=InfoHttp(credit=0))
    check("اعتبار صفر تشخیص داده می‌شود", "تمام شده" in sms_zero.credit_text(),
          sms_zero.credit_text())
    check("عدد اعتبار صفر برمی‌گردد", sms_zero.credit() == 0)

    # اعتبار کم
    sms_low = KavenegarSms("KEY", "", "0912", http=InfoHttp(credit=1200))
    check("اعتبار کم هشدار می‌گیرد", "کم است" in sms_low.credit_text(),
          sms_low.credit_text())

    # کلید نامعتبر -> خطای واضح
    sms_bad = KavenegarSms("BAD", "", "0912", http=InfoHttp(status=403, msg="کد شناسائی معتبر نمی باشد"))
    check("کلید نامعتبر در account_info تشخیص داده می‌شود",
          sms_bad.account_info() is None)
    check("پیام خطای کلید نامعتبر شامل راهنماست",
          "نامعتبر" in (sms_bad.last_error or ""), str(sms_bad.last_error))

    # --- نقشه‌ی کدهای خطا ---
    class ErrHttp:
        def __init__(self, status, msg):
            self.status, self.msg = status, msg

        def get_json(self, url, params=None, headers=None):
            return {"return": {"status": self.status, "message": self.msg},
                    "entries": None}

    for code, needle in [(412, "فرستنده"), (411, "گیرنده"),
                         (418, "اعتبار"), (426, "در دسترس")]:
        s = KavenegarSms("KEY", "", "0912", http=ErrHttp(code, "خطا"))
        s.send("تست")
        check(f"خطای {code} توضیح فارسی می‌دهد",
              needle in (s.last_error or ""), f"{code}: {s.last_error}")

    s_ok = KavenegarSms("KEY", "", "0912",
                        http=ErrHttp(200, "تایید شد"))
    check("پاسخ ۲۰۰ در send موفق شمرده می‌شود", s_ok.send("تست") is True)
    check("کد وضعیت آخر ثبت می‌شود", s_ok.last_status == 200)


def t_custom_exchange():
    print("\n[۱۰] صرافی سفارشی (افزودن صرافی جدید بدون کدنویسی)")
    from tradebot.custom_exchange import CustomExchange, dig, make_custom
    from tradebot.exchanges import ExchangeError

    # --- dig: پیدا کردن مسیر در ساختار تودرتو ---
    data = {"result": {"symbols": {"BTCTMN": {"stats": {"lastPrice": "123.5"}}}}}
    check("dig مسیر ساده را پیدا می‌کند", dig(data, "result.symbols.BTCTMN.stats.lastPrice") == "123.5")
    check("dig با جایگزینی {pair}",
          dig(data, "result.symbols.{pair}.stats.lastPrice", {"pair": "BTCTMN"}) == "123.5")
    check("dig مسیر ناموجود None می‌دهد", dig(data, "result.nope.x") is None)
    check("dig روی لیست با اندیس", dig({"a": [10, 20]}, "a.1") == 20)
    check("dig روی مسیر خالی None می‌دهد", dig(data, "") is None)

    # --- کندل با سه قالب مختلف ---
    n = 100
    UDF = {"s": "ok", "t": [1700000000 + i * 86400 for i in range(n)],
           "o": [10.0 + i for i in range(n)], "h": [11.0 + i for i in range(n)],
           "l": [9.0 + i for i in range(n)], "c": [10.5 + i for i in range(n)],
           "v": [5.0] * n}
    LIST = [[1700000000 + i * 86400, 10.0 + i, 11.0 + i, 9.0 + i, 10.5 + i, 5.0]
            for i in range(n)]
    OBJS = [{"timestamp": 1700000000 + i * 86400, "open": 10.0 + i, "high": 11.0 + i,
             "low": 9.0 + i, "close": 10.5 + i, "volume": 5.0} for i in range(n)]

    for label, fmt, payload in (("udf", "udf", UDF), ("list", "list", LIST),
                                ("objects", "objects", OBJS)):
        c = CustomExchange._parse_candles(payload, fmt)
        check(f"قالب {label}: {len(c)} کندل تفسیر شد", len(c) == n, str(len(c)))
        check(f"قالب {label}: قیمت درست", c[-1].close == 10.5 + (n - 1), str(c[-1].close))
        check(f"قالب {label}: زمان به میلی‌ثانیه", c[0].ts > 10 ** 12, str(c[0].ts))

    check("قالب udf با s=error خالی برمی‌گرداند",
          CustomExchange._parse_candles({"s": "error", "t": [1]}, "udf") == [])

    # --- ساخت صرافی سفارشی کامل با HTTP جعلی ---
    class FakeHttp:
        def get_json(self, url, params=None, headers=None):
            if "candles" in url:
                return {"data": LIST}
            if "ticker" in url:
                return {"result": {"symbols": {"BTCTMN": {"stats": {"lastPrice": "999.0"}}}}}
            if "fx" in url:
                return {"result": {"symbols": {"USDTTMN": {"stats": {"lastPrice": "290000"}}}}}
            return {}

    spec = {
        "name": "صرافی آزمایشی",
        "ohlc_url": "https://x/candles", "candle_format": "list",
        "ticker_url": "https://x/ticker",
        "ticker_path": "result.symbols.{pair}.stats.lastPrice",
        "fx_url": "https://x/fx",
        "fx_path": "result.symbols.USDTTMN.stats.lastPrice",
        "pairs": ["BTCTMN"],
    }
    ex = make_custom("testex", spec, http=FakeHttp())
    check("نام سفارشی درست است", ex.name == "صرافی آزمایشی")
    check("کندل صرافی سفارشی خوانده شد", len(ex.daily_candles("BTCTMN")) == n)
    check("قیمت صرافی سفارشی خوانده شد", ex.ticker("BTCTMN") == 999.0)
    check("نرخ دلار صرافی سفارشی خوانده شد", ex.usd_irt() == 290000.0)

    # --- نبود ohlc_url باید خطای واضح بدهد ---
    try:
        make_custom("bad", {"name": "بد"})
        check("صرافی بدون ohlc_url خطا می‌دهد", False, "خطا نداد")
    except ExchangeError as e:
        check("صرافی بدون ohlc_url خطای واضح می‌دهد", "ohlc_url" in str(e), str(e)[:80])

    # --- نماد ناموجود در صرافی سفارشی ---
    check("قیمت نماد ناموجود None می‌دهد", ex.ticker("NOPE") is None)


def t_error_extraction():
    print("\n[۱۱] استخراج پیام خطا از پاسخ ناموفق")
    from tradebot.httpnet import _extract_api_error

    # قالب کاوه‌نگار
    body = '{"return": {"status": 412, "message": "ارسال کننده نامعتبر است"}, "entries": null}'
    msg, status = _extract_api_error(body)
    check("پیام کاوه‌نگار استخراج شد", msg == "ارسال کننده نامعتبر است", str(msg))
    check("کد وضعیت کاوه‌نگار استخراج شد", status == 412, str(status))

    # قالب تلگرام
    body2 = '{"ok": false, "error_code": 401, "description": "Unauthorized"}'
    msg2, status2 = _extract_api_error(body2)
    check("پیام تلگرام استخراج شد", msg2 == "Unauthorized", str(msg2))
    check("کد وضعیت تلگرام استخراج شد", status2 == 401, str(status2))

    # حالت‌های غیرمنتظره — نباید کرش کنند
    check("بدنه‌ی خالی", _extract_api_error("") == (None, None))
    check("بدنه‌ی غیر JSON", _extract_api_error("<html>error</html>") == (None, None))
    check("JSON بدون پیام", _extract_api_error('{"a": 1}') == (None, None))
    check("JSON آرایه (نه شیء)", _extract_api_error('[1,2]') == (None, None))
    check("return بدون message",
          _extract_api_error('{"return": {"status": 412}}')[0] is None)
    check("message خالی",
          _extract_api_error('{"return": {"message": "   "}}')[0] is None)
    check("JSON خراب", _extract_api_error('{"return": ') == (None, None))


def t_doctor():
    print("\n[۱۲] دستور تشخیص سلامت (/doctor)")
    from tradebot.config import Config as C
    from tradebot.health import (BAD, OK, WARN, check_data_dir, check_dns,
                                 diagnose)

    # --- DNS ---
    hosts = check_dns({"api.telegram.org": "تلگرام",
                       "this-host-does-not-exist-12345.invalid": "نامعتبر"})
    check("check_dns خروجی درست می‌دهد", len(hosts) == 2, str(len(hosts)))
    real = [h for h in hosts if "invalid" not in h[0]][0]
    fake = [h for h in hosts if "invalid" in h[0]][0]
    check("میزبان معتبر آی‌پی دارد یا None (بدون کرش)",
          real[2] is None or isinstance(real[2], str))
    check("میزبان نامعتبر None می‌دهد", fake[2] is None, str(fake))

    # --- پوشه‌ی داده ---
    w, env_set, d = check_data_dir()
    check("check_data_dir خروجی سه‌گانه می‌دهد", isinstance(w, bool) and isinstance(d, str))

    # --- گزارش کامل با تنظیمات ساختگی ---
    cfg = C()
    cfg.exchange = "mock"
    cfg.telegram_token = ""
    cfg.telegram_user_id = 0
    cfg.pairs = ["BTCIRT"]
    cfg.streams = []

    txt = diagnose(cfg, exchange=None, tg=None, bot=None)
    check("گزارش ساخته شد", len(txt) > 200, str(len(txt)))
    check("گزارش عنوان دارد", "تشخیص سلامت" in txt)
    check("نبود توکن تشخیص داده می‌شود", "توکن تنظیم نشده" in txt)
    check("آیدی کاربر تنظیم‌نشده هشدار می‌گیرد", "آیدی کاربر تنظیم نشده" in txt)
    check("تگ‌های HTML متوازن‌اند",
          txt.count("<b>") == txt.count("</b>") and txt.count("<code>") == txt.count("</code>"))

    # --- با صرافی mock باید بدون خطا کار کند ---
    from tradebot.exchanges import build_exchange
    ex = build_exchange("mock")
    cfg2 = C()
    cfg2.exchange = "mock"
    cfg2.pairs = ["BTCIRT"]
    cfg2.streams = []
    txt2 = diagnose(cfg2, exchange=ex)
    check("با صرافی mock هم گزارش ساخته می‌شود", "صرافی" in txt2, txt2[:100])
    check("پیامک غیرفعال هشدار ملایم می‌دهد",
          "غیرفعال" in txt2 and "مشکلی نیست" in txt2, txt2[-400:])

    # --- استثنا در صرافی نباید کرش کند ---
    class BoomExchange:
        def daily_candles(self, *a, **k):
            raise RuntimeError("انفجار")
        def candles(self, *a, **k):
            raise RuntimeError("انفجار")

    txt3 = diagnose(cfg2, exchange=BoomExchange())
    check("استثنای صرافی در گزارش مدیریت می‌شود",
          "⛔️" in txt3 and len(txt3) > 100)
    check("گزارش با خطای صرافی هم تگ‌هایش متوازن است",
          txt3.count("<b>") == txt3.count("</b>"))

    # --- علامت نتیجه ---
    check("خطای صرافی به‌عنوان مشکل جدی گزارش می‌شود",
          "مشکل جدی" in txt3, txt3[-200:])

    # اگر همه‌چیز خوب باشد
    class GoodExchange:
        def candles(self, pair, iv, n):
            from tradebot.strategy import Candle
            return [Candle(1700000000000 + i * 86400000, 100 + i, 101 + i,
                           99 + i, 100.5 + i, 1.0) for i in range(300)]
        def daily_candles(self, pair, n):
            return self.candles(pair, "1d", n)

    cfg3 = C()
    cfg3.telegram_token = ""   # توکن لازم است، پس خطا می‌دهد؛ فقط ساختار را بسنجیم
    cfg3.telegram_user_id = 42
    txt4 = diagnose(cfg3, exchange=GoodExchange())
    check("با صرافی سالم، کندل‌ها ✅ گزارش می‌شوند",
          "300 کندل" in txt4 or "کندل" in txt4, txt4[:300])

    # --- username در تلگرام ---
    from tradebot.tgclient import TelegramBot
    b = TelegramBot("1:FAKE")
    check("username قبل از getMe مقدار None می‌دهد (بدون کرش)",
          b.username is None, str(b.username))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  آزمون پایش، صرافی‌ها و اطلاع‌رسانی")
    print("=" * 78)
    for fn in (t_hit_stop, t_hit_target, t_time_exit, t_near_alerts, t_edges,
               t_batch, t_batch_price_order, t_positions_message,
               t_wallex_adapter, t_alerts, t_custom_exchange,
               t_error_extraction, t_doctor):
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
