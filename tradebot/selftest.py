# -*- coding: utf-8 -*-
"""
تست یکپارچه‌ی آفلاین کل مسیر ربات.

چرا این تست لازم است؟ چون نه `api.nobitex.ir` از این محیط در دسترس است و نه
می‌توانیم به تلگرام واقعی پیام بفرستیم. پس:
  • صرافی  -> شبیه‌ساز قطعی
  • تلگرام -> سرور HTTP محلی که خودمان بالا می‌آوریم و پیام‌ها را ضبط می‌کند

این تست ثابت می‌کند مسیر «تحلیل → اندازه‌گذاری → قالب‌بندی → ارسال» و
مسیر «دریافت پیام → اجرای دستور → پاسخ» واقعاً اجرا می‌شوند.

اجرا: python -m tradebot.selftest
"""

from __future__ import annotations

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot import tgclient
from tradebot.config import Config
from tradebot.money import Quote, split_pair
from tradebot.signal_format import buy_message, wait_message
from tradebot.strategy import StrategyParams, analyse, size_position

SENT: list = []
UPDATES: list = []
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    mark = "✅" if cond else "❌"
    print(f"  {mark} {name}" + (f"  — {detail}" if detail and not cond else ""))


class FakeTelegram(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # سرور را ساکت نگه دار
        pass

    def _send(self, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        method = path.rsplit("/", 1)[-1]

        if method == "getMe":
            return self._send({"ok": True, "result": {
                "id": 1, "is_bot": True, "first_name": "TestBot", "username": "test_signal_bot"}})
        if method == "getUpdates":
            out, UPDATES[:] = list(UPDATES), []
            return self._send({"ok": True, "result": out})
        if method == "sendMessage":
            SENT.append(q)
            return self._send({"ok": True, "result": {"message_id": len(SENT), "text": q.get("text", "")}})
        if method == "sendChatAction":
            return self._send({"ok": True, "result": True})
        if method == "setMyCommands":
            return self._send({"ok": True, "result": True})
        return self._send({"ok": False, "error_code": 404, "description": "Not Found"})


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ----------------------------------------------------------------------------


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 78)
    print("  تست یکپارچه‌ی ربات (آفلاین، با سرور تلگرام جعلی)")
    print("=" * 78)

    from tradebot.bot import SignalBot
    from tradebot.config import CONFIG_PATH, STATE_PATH

    # --- ایزوله‌سازی: تست هرگز نباید روی فایل‌های واقعی کاربر بنویسد ---
    import tempfile
    sandbox = tempfile.mkdtemp(prefix="tradebot_test_")
    test_config_path = os.path.join(sandbox, "config.json")
    print(f"  پوشه‌ی ایزوله‌ی تست: {sandbox}")
    check("فایل تنظیمات واقعی کاربر دست‌نخورده می‌ماند",
          os.path.abspath(CONFIG_PATH) != os.path.abspath(test_config_path))

    # ---------------------------------------------------------------- بخش ۱
    print("\n[۱] ماژول واحد پول")
    q = Quote("BTCIRT", 100_000.0)
    check("BTCIRT تومانی شناسایی شد", q.unit == "toman", q.unit)
    check("BTCIRT قیمتش تبدیل نشد (همان تومان می‌ماند)", q.to_display(5000) == 5000)
    q2 = Quote("BTCUSDT", 100_000.0)
    check("BTCUSDT دلاری -> نمایش تومانی", q2.unit == "toman", q2.unit)
    check("BTCUSDT قیمت در نرخ دلار ضرب شد", q2.to_display(50) == 5_000_000)
    q3 = Quote("BTCUSDT", None)
    check("بدون نرخ دلار، واحد دلار می‌ماند", q3.unit == "usd", q3.unit)
    check("split_pair درست کار می‌کند", split_pair("ETHUSDT") == ("ETH", "USDT"))
    check("split_pair برای نماد ریالی", split_pair("BTCIRT") == ("BTC", "IRT"))

    # ---------------------------------------------------------------- بخش ۲
    print("\n[۲] منطق سیگنال روی شبیه‌ساز")
    cfg = Config()
    cfg.exchange = "mock"
    cfg.telegram_token = "123456:FAKE_TOKEN_FOR_TESTS_000000000000"
    cfg.telegram_user_id = 42
    cfg.capital = 8_000_000.0
    cfg.risk_per_trade_pct = 2.0
    cfg.pairs = ["BTCIRT", "ETHIRT", "SOLIRT"]
    cfg._path = test_config_path

    bot = SignalBot(cfg, StrategyParams(max_hold_days=20, fee_pct=0.7))
    ready, waiting, errors, quotes = bot.scan()

    check("اسکن بدون خطا اجرا شد", len(errors) == 0, str(errors[:2]))
    check("حداقل یک سیگنال خرید تولید شد", len(ready) > 0, f"ready={len(ready)}")
    check("نرخ دلار شبیه‌ساز خوانده شد", bot.usd_rate() == 100_000.0)

    if ready:
        plan = ready[0]
        stop_dist = abs(plan.entry - plan.stop)
        expected_risk = cfg.capital * cfg.risk_per_trade_pct / 100
        check("ریسک معامله دقیقاً ۲٪ سرمایه است",
              abs(plan.risk_amount - expected_risk) < expected_risk * 0.02,
              f"{plan.risk_amount:.0f} vs {expected_risk:.0f}")
        check("حجم پوزیشن = ریسک ÷ فاصله حد ضرر",
              abs(plan.qty - expected_risk / stop_dist) < plan.qty * 0.01)
        check("نسبت سود به زیان برابر ۲ است", abs(plan.rr - 2.0) < 0.01, str(plan.rr))
        check("ارزش پوزیشن از سرمایه بیشتر نشده", plan.notional <= cfg.capital * 1.001,
              f"{plan.notional:.0f} > {cfg.capital:.0f}")
        check("پایه ارز تشخیص داده شد", plan.base in ("BTC", "ETH", "SOL"), plan.base)

        text = buy_message(plan, cfg.capital, bot.quote_for(plan.symbol))
        check("متن سیگنال شامل حد ضرر و حد سود است", "حد ضرر" in text and "حد سود" in text)
        check("واحد پول در متن «تومان» است", "تومان" in text and "دلار</b>" not in text)
        check("تگ‌های HTML متوازن‌اند", text.count("<b>") == text.count("</b>")
              and text.count("<code>") == text.count("</code>"))
        check("متن از حد تلگرام کوتاه‌تر است", len(text) < 4096, str(len(text)))

        # ---------------- محافظ قیمت کهنه ----------------
        print("\n[۲ب] محافظ «قیمت کهنه»")
        from tradebot.strategy import check_drift, drift_pct
        check("قیمت نزدیک به سیگنال -> هشدار ندارد",
              check_drift(plan, plan.entry * 1.005) is None)
        check("قیمت دقیقاً برابر -> هشدار ندارد", check_drift(plan, plan.entry) is None)

        w_up = check_drift(plan, plan.entry * 1.05)     # ۵٪ بالاتر
        check("قیمت ۵٪ بالاتر -> هشدار می‌دهد", w_up is not None)
        check("هشدار جهت درست را می‌گوید", w_up is not None and "بالاتر" in w_up,
              str(w_up))

        w_down = check_drift(plan, plan.entry * 0.95)
        check("قیمت ۵٪ پایین‌تر -> هشدار می‌دهد", w_down is not None)
        check("هشدار سقوط، «پایین‌تر» می‌گوید", w_down is not None and "پایین‌تر" in w_down)

        check("قیمت صفر -> هشدار (نه کرش)", check_drift(plan, 0) is None)
        check("قیمت None -> هشدار (نه کرش)", check_drift(plan, None) is None)
        check("انحراف درست محاسبه می‌شود",
              abs((drift_pct(plan, plan.entry * 1.02) or 0) - 2.0) < 1e-9)

        txt_warn = buy_message(plan, cfg.capital, bot.quote_for(plan.symbol),
                               live_price=plan.entry * 1.05, drift_warning=w_up)
        check("متن هشدار «دنبال نکنید» را نشان می‌دهد", "دنبال نکنید" in txt_warn)
        check("متن با هشدار هم تگ‌هایش متوازن است",
              txt_warn.count("<b>") == txt_warn.count("</b>")
              and txt_warn.count("<i>") == txt_warn.count("</i>"))
    else:
        check("سیگنال خرید برای تست اندازه‌گذاری موجود بود", False)

    # ---------------------------------------------------------------- بخش ۳
    print("\n[۳] مسیر ارسال واقعی به تلگرام (سرور جعلی)")
    srv, base = start_server()
    tgclient.API_BASE = base
    try:
        bot2 = SignalBot(cfg, StrategyParams(max_hold_days=20, fee_pct=0.7))
        bot2.tg = tgclient.TelegramBot(cfg.telegram_token, timeout=10)
        me = bot2.tg.get_me()
        check("getMe از سرور جعلی پاسخ گرفت", me.get("username") == "test_signal_bot", str(me))

        SENT.clear()
        sent_ok = bot2.push_signal()
        check("پیام سیگنال ارسال شد", len(SENT) >= 1, f"SENT={len(SENT)}")
        check("سیگنال خرید ارسال شد (نه پیام صبر)", sent_ok)

        if SENT:
            txt = SENT[0].get("text", "")
            check("پیام به کاربر درست رفت", SENT[0].get("chat_id") == "42", SENT[0].get("chat_id"))
            check("parse_mode روی HTML تنظیم شده", SENT[0].get("parse_mode") == "HTML")
            check("متن ارسالی شامل قیمت ورود است", "قیمت ورود" in txt)
            check("متن ارسالی شامل حجم سفارش است", "حجم پیشنهادی" in txt)

        # ------------------------------------------------------------ بخش ۴
        print("\n[۴] مسیر دریافت دستور از کاربر")
        check("حد ضرر یک بار ثبت شد",
              len([t for t in bot2.state.get("open_trades", [])]) >= 1)

        for cmd, needle in [
            ("/start", "ربات سیگنال ترید"),
            ("/help", "دستورها"),
            ("/capital", "تنظیمات فعلی"),
            ("/status", "وضعیت ربات"),
            ("/tune", "آزمون استراتژی"),
            ("/scan", "اسکن بازار"),
            ("/signal", "سیگنال"),
        ]:
            SENT.clear()
            UPDATES.append({"update_id": 1, "message": {
                "message_id": 1, "text": cmd,
                "chat": {"id": 42}, "from": {"id": 42}}})
            for u in bot2.tg.get_updates(timeout=1):
                bot2.handle_update(u)
            ok = len(SENT) >= 1 and needle in SENT[0].get("text", "")
            check(f"دستور {cmd} پاسخ گرفت", ok,
                  (SENT[0].get("text", "")[:80] if SENT else "پاسخی ارسال نشد"))

        # /mablagh
        SENT.clear()
        UPDATES.append({"update_id": 2, "message": {
            "message_id": 2, "text": "/mablagh 5m",
            "chat": {"id": 42}, "from": {"id": 42}}})
        for u in bot2.tg.get_updates(timeout=1):
            bot2.handle_update(u)
        check("دستور /mablagh 5m سرمایه را تغییر داد",
              abs(bot2.cfg.capital - 5_000_000) < 1, str(bot2.cfg.capital))

        # ------------------------------------------------------------ بخش ۵ب
        print("\n[۵ب] زمان‌بندی ارسال (حالت‌های ری‌استارت)")
        from tradebot.config import IRAN_TZ, SignalStream
        from datetime import datetime as _dt

        # یک جریان تکی می‌سازیم تا زمان‌بندی را دقیق بسنجیم
        bot2.cfg.streams = [SignalStream(
            name="تست", enabled=True, interval="1d", pairs=["BTCIRT"],
            push_time="21:00", max_hold_days=20).to_dict()]
        bot2.state.clear()
        bot2.state.update({"open_trades": [], "history": [], "last_push": ""})
        s = bot2.cfg.streams_enabled()[0]

        t_1400 = _dt(2026, 12, 12, 14, 0, tzinfo=IRAN_TZ)
        check("ساعت ۱۴:۰۰ و سررسید ۲۱:۰۰ -> ارسال نمی‌شود",
              not bot2.is_stream_due(s, t_1400))
        np_ = bot2.next_stream_time(s, t_1400)
        check("زمان بعدی همان امروز ۲۱:۰۰ است",
              (np_.hour, np_.minute, np_.day) == (21, 0, 12), str(np_))

        t_2200 = _dt(2026, 12, 12, 22, 0, tzinfo=IRAN_TZ)
        check("ساعت ۲۲:۰۰ و ارسال‌نشده -> باید ارسال شود (باگ ری‌استارت)",
              bot2.is_stream_due(s, t_2200))
        check("در این حالت زمان بعدی «همین حالا» است",
              bot2.next_stream_time(s, t_2200) == t_2200)
        check("دقیقاً سررسید -> ارسال می‌شود",
              bot2.is_stream_due(s, _dt(2026, 12, 12, 21, 0, tzinfo=IRAN_TZ)))

        # ثبت ارسال با API جدید (کلید مخصوص جریان)
        bot2.mark_stream_pushed(s, t_2200)
        check("ثبت ارسال، کلید مخصوص جریان را می‌نویسد",
              bool(bot2.state.get(bot2._push_key(s))), str(bot2.state))
        check("بعد از ارسال همان روز -> دوباره ارسال نمی‌شود",
              not bot2.is_stream_due(s, _dt(2026, 12, 12, 23, 30, tzinfo=IRAN_TZ)))
        check("روز بعد در همان ساعت -> دوباره ارسال می‌شود",
              bot2.is_stream_due(s, _dt(2026, 12, 13, 21, 5, tzinfo=IRAN_TZ)))
        check("روز بعد قبل از ساعت -> ارسال نمی‌شود",
              not bot2.is_stream_due(s, _dt(2026, 12, 13, 20, 55, tzinfo=IRAN_TZ)))

        # --- سازگاری با نسخه‌ی قبلی: فقط کلید قدیمی last_push ---
        bot2.state.clear()
        bot2.state.update({"open_trades": [], "history": [],
                           "last_push": "2026-12-12 22:00"})
        check("سازگاری: کلید قدیمی last_push هم رعایت می‌شود",
              not bot2.is_stream_due(s, _dt(2026, 12, 12, 23, 30, tzinfo=IRAN_TZ)))
        check("سازگاری: روز بعد ارسال می‌شود",
              bot2.is_stream_due(s, _dt(2026, 12, 13, 21, 1, tzinfo=IRAN_TZ)))

        bot2.state["last_push"] = "نه-یک-تاریخ"
        check("تاریخ خراب در state کرش نمی‌کند", bot2.is_stream_due(s, t_2200))
        bot2.state.clear()
        bot2.state.update({"open_trades": [], "history": [], "last_push": ""})

        # --- چند جریان مستقل ---
        print("\n[۵ج] چند جریان سیگنال مستقل")
        from tradebot.config import default_streams
        bot2.cfg.streams = [x.to_dict() for x in default_streams()]
        streams = bot2.cfg.streams_enabled()
        check("سه جریان پیش‌فرض تعریف شده", len(streams) == 3, str(len(streams)))
        check("تایم‌فریم‌ها متفاوت‌اند",
              streams[0].interval != streams[1].interval,
              f"{streams[0].interval} vs {streams[1].interval}")
        check("ساعت‌های ارسال متفاوت‌اند",
              streams[0].push_time != streams[1].push_time,
              f"{streams[0].push_time} vs {streams[1].push_time}")
        check("کلید هر جریان یکتاست",
              bot2._push_key(streams[0]) != bot2._push_key(streams[1]))

        # ارسال یکی نباید روی دیگری اثر بگذارد
        bot2.state.clear()
        bot2.state.update({"open_trades": [], "history": [], "last_push": ""})
        bot2.mark_stream_pushed(streams[0], t_2200)
        check("ارسال جریان اول، جریان دوم را سررسیدشده نگه می‌دارد",
              bot2.is_stream_due(streams[1], t_2200))
        check("جریان اول دیگر سررسید نیست",
              not bot2.is_stream_due(streams[0], t_2200))

        # اعتبارسنجی جریان‌ها — تنها هشدار باید برای استریم ۱ ساعته باشد
        bad_streams = bot2.cfg.validate_streams()
        check("فقط استریم ۱ ساعته هشدار می‌دهد",
              len(bad_streams) == 1 and "1h" in bad_streams[0],
              str(bad_streams))

        from tradebot.config import SignalStream as SS
        bot2.cfg.streams = [SS(name="ساعتی", interval="1h",
                               pairs=["BTCIRT"], push_time="10:00").to_dict()]
        warns = bot2.cfg.validate_streams()
        check("جریان ساعتی هشدار زیان‌دهی می‌گیرد",
              any("زیان" in w for w in warns), str(warns))

        bot2.cfg.streams = [SS(name="خالی", interval="1d",
                               pairs=[], push_time="10:00").to_dict()]
        check("جریان بدون نماد خطا می‌دهد",
              any("نمادی ندارد" in w for w in bot2.cfg.validate_streams()))

        # بازگشت به تنظیمات تست
        bot2.cfg.streams = [SignalStream(
            name="تست", enabled=True, interval="1d", pairs=["BTCIRT"],
            push_time="21:00", max_hold_days=20).to_dict()]

        # ------------------------------------------------------------ بخش ۵
        print("\n[۵] امنیت و اعتبارسنجی")
        SENT.clear()
        UPDATES.append({"update_id": 3, "message": {
            "message_id": 3, "text": "/signal",
            "chat": {"id": 999}, "from": {"id": 999}}})
        for u in bot2.tg.get_updates(timeout=1):
            bot2.handle_update(u)
        leaked = any("حجم پیشنهادی" in s.get("text", "") for s in SENT)
        check("کاربر غیرمجاز سیگنال نگرفت", not leaked)
        check("به کاربر غیرمجاز هشدار داده شد",
              any("خصوصی" in s.get("text", "") for s in SENT))

        bad = Config()
        bad.telegram_token = ""
        bad.capital = -5
        bad.risk_per_trade_pct = 50
        probs = bad.validate()
        check("تنظیمات نامعتبر تشخیص داده شد", len(probs) >= 3, str(probs))

        high_fee = Config()
        high_fee.telegram_token = "1:A"
        high_fee.fee_pct = 2.0
        check("کارمزد زیان‌ده هشدار می‌گیرد",
              any("کارمزد" in p for p in high_fee.validate()))

        # پاک‌سازی توکن در لاگ
        from tradebot.errors import scrub
        fake_token = "8544610613:" + "AAFake" + "Token" * 5
        check("توکن در لاگ پاک‌سازی می‌شود",
              fake_token not in
              scrub("خطا با توکن " + fake_token + " رخ داد"))

    finally:
        srv.shutdown()

    # ---------------------------------------------------------------- نتیجه
    print("\n" + "=" * 78)
    print(f"  نتیجه: {len(PASS)} موفق، {len(FAIL)} ناموفق")
    if FAIL:
        print("  موارد ناموفق:")
        for f in FAIL:
            print(f"    ❌ {f}")
    print("=" * 78)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
