# -*- coding: utf-8 -*-
"""
گره‌های اطلاع‌رسانی — تلگرام و پیامک.

چرا هر دو؟
    تلگرام: رایگان، فوری، نوتیفیکیشن گوشی، امکان پاسخ دادن. ولی به
    اینترنت (و در ایران معمولاً به پروکسی) نیاز دارد.
    پیامک:   بدون اینترنت هم می‌رسد، ولی هزینه دارد و دوطرفه نیست.

برای هشدار حد ضرر، اگر اینترنت شما قطع شود تلگرام نمی‌آید و پیامک
می‌آید. پس هر دو را پشتیبانی می‌کنیم و شما انتخاب می‌کنید.

وضعیت تست:
    تلگرام   — کامل تست شده (با سرور جعلی، در selftest)
    پیامک    — کد بر اساس مستندات عمومی سرویس‌ها نوشته شده، ولی از این
               محیط قابل تست نیست (توکن واقعی لازم است). قبل از اتکا،
               با `--test-sms` امتحانش کنید.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional

from .httpnet import HttpClient, NetError, PermanentError


# ----------------------------------------------------------------------------
# پایه
# ----------------------------------------------------------------------------


class Alerter:
    """گره‌ی اطلاع‌رسانی. هر گره باید send() داشته باشد."""

    name = "پایه"

    def send(self, text: str, critical: bool = False) -> bool:
        raise NotImplementedError

    def available(self) -> bool:
        return True

    def describe(self) -> str:
        return self.name


# ----------------------------------------------------------------------------
# پیامک — کاوه‌نگار
# ----------------------------------------------------------------------------


class KavenegarSms(Alerter):
    """
    پیامک از طریق کاوه‌نگار (kavenegar.com).

    نحوه‌ی کار: یک حساب کاربری بسازید، API Key بگیرید و شماره‌ی خودتان را
    تأیید کنید. کاوه‌نگار برای ارسال به شماره‌ی خودتان (ارسال آزاد) نیاز به
    خط خدماتی ندارد.

    نکته: متن پیامک فارسی و بدون تگ HTML فرستاده می‌شود (قالب‌بندی تلگرام
    در پیامک معنا ندارد).

    endpoint‌ها (روی API واقعی بررسی شده‌اند):
        حساب : GET /v1/{key}/account/info.json   -> remaincredit، expiredate
        ارسال: GET /v1/{key}/sms/send.json       -> return.status=200
        (توجه: /sms/send بدون .json وجود ندارد — خطای ۴۰۴ می‌دهد)
    """

    name = "پیامک (کاوه‌نگار)"
    BASE = "https://api.kavenegar.com/v1"

    # کدهای خطای کاوه‌نگار که معنی‌شان را می‌دانیم
    ERROR_HINTS = {
        400: "پارامترهای درخواست نامعتبر است",
        401: "کلید API نامعتبر است",
        403: "کلید شناسایی نامعتبر است",
        411: "شماره‌ی گیرنده نامعتبر است",
        412: "شماره‌ی فرستنده نامعتبر است — در پنل یک خط بگذارید یا sms_sender را پر کنید",
        414: "متن پیام حاوی کلمه‌ی فیلترشده است",
        417: "تاریخ ارسال نامعتبر است",
        418: "اعتبار حساب کافی نیست — حساب را شارژ کنید",
        422: "داده‌ها ناقص است",
        426: "سرویس کاوه‌نگار در دسترس نیست",
        428: "شماره‌ی گیرنده مسدود است",
        431: "ساختار پیام نامعتبر است",
        432: "کاراکتر غیرمجاز در متن پیام",
    }

    def __init__(self, api_key: str, sender: str, receiver: str,
                 http: Optional[HttpClient] = None):
        self.api_key = (api_key or "").strip()
        self.sender = (sender or "").strip()
        self.receiver = (receiver or "").strip()
        self.http = http or HttpClient(timeout=25, retries=2)
        self.last_error: Optional[str] = None
        self.last_status: Optional[int] = None

    def available(self) -> bool:
        return bool(self.api_key and self.receiver)

    def describe(self) -> str:
        if not self.available():
            return "پیامک: تنظیم نشده"
        masked = self.receiver[:4] + "***" + self.receiver[-2:] if len(self.receiver) > 6 else "***"
        return f"پیامک: فعال (به {masked})"

    # ---------------------------------------------------------------- حساب
    def account_info(self) -> Optional[dict]:
        """
        اعتبار و تاریخ انقضای حساب را می‌خواند.

        چرا مهم است؟ اگر اعتبار حساب تمام شود، هشدار حد ضرر **بی‌صدا**
        نمی‌آید. با این تابع می‌شود قبل از وقوعش فهمید.
        """
        if not self.api_key:
            self.last_error = "کلید API تنظیم نشده"
            return None
        try:
            data = self.http.get_json(f"{self.BASE}/{self.api_key}/account/info.json")
        except PermanentError as e:
            self.last_error = f"کاوه‌نگار کلید را رد کرد: {e}"
            return None
        except NetError as e:
            self.last_error = f"ارتباط با کاوه‌نگار برقرار نشد: {e}"
            return None

        status = ((data or {}).get("return") or {}).get("status")
        self.last_status = status
        if status != 200:
            self.last_error = self._explain(data)
            return None
        return (data or {}).get("entries") or {}

    def credit(self) -> Optional[int]:
        """اعتبار باقی‌مانده به ریال."""
        info = self.account_info()
        if not info:
            return None
        try:
            return int(info.get("remaincredit"))
        except (TypeError, ValueError):
            return None

    def credit_text(self) -> str:
        """متن خوانا از اعتبار و انقضا."""
        info = self.account_info()
        if not info:
            return f"نامعلوم ({self.last_error or 'خطا'})"
        try:
            credit = int(info.get("remaincredit", 0))
        except (TypeError, ValueError):
            credit = 0
        parts = [f"{credit:,} ریال"]
        if credit <= 0:
            parts.append("⛔️ اعتبار تمام شده — پیامک نمی‌رسد")
        elif credit < 5000:
            parts.append("⚠️ اعتبار کم است")
        exp = info.get("expiredate")
        if exp:
            try:
                import datetime as _dt
                d = _dt.datetime.fromtimestamp(int(exp))
                parts.append(f"انقضا: {d:%Y-%m-%d}")
                # تاریخ انقضای گذشته یعنی حساب باید تمدید شود.
                # مهم است چون ممکن است ارسال پیامک متوقف شود.
                if d.date() < _dt.date.today():
                    days = (_dt.date.today() - d.date()).days
                    parts.append(
                        f"⛔️ **منقضی شده** ({days} روز پیش) — "
                        f"حساب کاوه‌نگار را تمدید کنید"
                    )
            except (ValueError, OSError, OverflowError):
                pass
        return " | ".join(parts)

    def expiry_info(self) -> Optional[dict]:
        """
        وضعیت انقضای حساب.

        خروجی: {"date": datetime, "expired": bool, "days_left": int}
        """
        info = self.account_info()
        if not info:
            return None
        exp = info.get("expiredate")
        if not exp:
            return None
        try:
            import datetime as _dt
            d = _dt.datetime.fromtimestamp(int(exp))
        except (ValueError, OSError, OverflowError):
            return None
        today = _dt.date.today()
        delta = (d.date() - today).days
        return {"date": d, "expired": delta < 0, "days_left": delta}

    def _explain(self, data) -> str:
        ret = (data or {}).get("return") or {}
        status = ret.get("status")
        msg = ret.get("message") or "پاسخ نامشخص"
        hint = self.ERROR_HINTS.get(status)
        return f"{msg}" + (f" ({hint})" if hint else "") + (f" [کد {status}]" if status else "")

    # ---------------------------------------------------------------- ارسال
    def send(self, text: str, critical: bool = False) -> bool:
        if not self.available():
            self.last_error = "کلید API یا شماره‌ی گیرنده تنظیم نشده"
            return False
        body = strip_html(text)
        # پیامک طولانی چند پیام حساب می‌شود؛ کوتاهش می‌کنیم
        if len(body) > 400:
            body = body[:397] + "..."
        try:
            url = f"{self.BASE}/{self.api_key}/sms/send.json"
            params = {"receptor": self.receiver, "message": body}
            if self.sender:
                params["sender"] = self.sender
            data = self.http.get_json(url, params=params)
        except PermanentError as e:
            self.last_error = f"کاوه‌نگار درخواست را رد کرد: {e}"
            return False
        except NetError as e:
            self.last_error = f"ارتباط با کاوه‌نگار برقرار نشد: {e}"
            return False

        status = ((data or {}).get("return") or {}).get("status")
        self.last_status = status
        if status == 200:
            return True
        self.last_error = self._explain(data)
        return False


# ----------------------------------------------------------------------------
# پیامک — قاصدک
# ----------------------------------------------------------------------------


class GhasedakSms(Alerter):
    """پیامک از طریق قاصدک (ghasedak.me)."""

    name = "پیامک (قاصدک)"
    URL = "https://api.ghasedak.me/v2/sms/send/simple"

    def __init__(self, api_key: str, receiver: str, sender: str = "",
                 http: Optional[HttpClient] = None):
        self.api_key = (api_key or "").strip()
        self.receiver = (receiver or "").strip()
        self.sender = (sender or "").strip()
        self.http = http or HttpClient(timeout=25, retries=2)
        self.last_error: Optional[str] = None

    def available(self) -> bool:
        return bool(self.api_key and self.receiver)

    def describe(self) -> str:
        return "پیامک: فعال" if self.available() else "پیامک: تنظیم نشده"

    def send(self, text: str, critical: bool = False) -> bool:
        if not self.available():
            self.last_error = "کلید API یا شماره‌ی گیرنده تنظیم نشده"
            return False
        # قاصدک POST می‌خواهد؛ اینجا از افزودن POST به httpnet پرهیز کردیم
        self.last_error = (
            "ارسال قاصدک فعلاً پشتیبانی نمی‌شود (نیاز به درخواست POST دارد). "
            "از کاوه‌نگار استفاده کنید یا در GitHub درخواست دهید."
        )
        return False


# ----------------------------------------------------------------------------
# ترکیب چند گره
# ----------------------------------------------------------------------------


class MultiAlerter:
    """
    پیام را به چند کانال می‌فرستد.

    critical_only در گره‌های ثانویه: پیامک فقط برای رویدادهای مهم
    (حد ضرر/حد سود) ارسال می‌شود، نه برای هر پیام معمولی. این‌طور
    هزینه‌ی پیامک کنترل می‌شود.
    """

    def __init__(self, channels: List[tuple], echo: bool = False):
        # channels: [(alerter, critical_only), ...]
        self.channels = channels
        self.echo = echo

    def describe(self) -> str:
        parts = []
        for a, crit in self.channels:
            if a.available():
                parts.append(a.describe() + (" [فقط مهم]" if crit else ""))
        return " | ".join(parts) if parts else "هیچ کانالی فعال نیست"

    def send(self, text: str, critical: bool = False) -> bool:
        any_ok = False
        for a, crit_only in self.channels:
            if crit_only and not critical:
                continue
            if not a.available():
                continue
            try:
                if a.send(text, critical=critical):
                    any_ok = True
                elif self.echo:
                    print(f"[{a.name}] ارسال ناموفق: {getattr(a, 'last_error', '')}")
            except Exception as e:  # noqa: BLE001
                if self.echo:
                    print(f"[{a.name}] خطای غیرمنتظره: {type(e).__name__}: {e}")
        return any_ok


# ----------------------------------------------------------------------------
# ابزار
# ----------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(text: str) -> str:
    """تگ‌های HTML تلگرام را برمی‌دارد و موجودیت‌ها را ساده می‌کند."""
    t = _TAG_RE.sub("", text or "")
    t = (t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
          .replace("&nbsp;", " "))
    # خطوط خالی پشت‌سرهم را یکی می‌کند
    while "\n\n\n" in t:
        t = t.replace("\n\n\n", "\n\n")
    return t.strip()


def build_sms_from_config(cfg, http: Optional[HttpClient] = None) -> Optional[Alerter]:
    """
    گره‌ی پیامک را از تنظیمات می‌سازد.

    فیلدهای موردانتظار در config.json:
        sms_enabled        : true/false
        sms_provider       : "kavenegar" | "ghasedak"
        sms_api_key        : کلید API
        sms_sender         : شماره‌ی خط فرستنده (اختیاری)
        sms_receiver       : شماره‌ی شما
    """
    if not getattr(cfg, "sms_enabled", False):
        return None
    provider = (getattr(cfg, "sms_provider", "") or "").strip().lower()
    key = getattr(cfg, "sms_api_key", "") or ""
    sender = getattr(cfg, "sms_sender", "") or ""
    receiver = getattr(cfg, "sms_receiver", "") or ""
    if provider == "kavenegar":
        return KavenegarSms(key, sender, receiver, http=http)
    if provider == "ghasedak":
        return GhasedakSms(key, receiver, sender, http=http)
    return None


def test_sms(alerter: Alerter) -> int:
    """آزمون ارسال پیامک. برای بررسی درست بودن کلید و شماره."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 70)
    print("  آزمون ارسال پیامک")
    print("=" * 70)
    if alerter is None:
        print("  ⛔️ پیامک در تنظیمات فعال نشده.")
        print("     در config.json این کلیدها را پر کنید:")
        print('       "sms_enabled": true,')
        print('       "sms_provider": "kavenegar",')
        print('       "sms_api_key": "...",')
        print('       "sms_receiver": "0912..."')
        return 2

    print(f"  گره: {alerter.describe()}")
    if not alerter.available():
        print("  ⛔️ کلید API یا شماره‌ی گیرنده خالی است.")
        return 2

    # --- مرحله ۱: بررسی حساب ---
    if hasattr(alerter, "credit_text"):
        print()
        print("  ── مرحله ۱: بررسی حساب ──")
        txt = alerter.credit_text()
        print(f"  اعتبار و وضعیت: {txt}")
        credit = getattr(alerter, "credit", lambda: None)()
        if credit is not None and credit <= 0:
            print()
            print("  ⛔️ اعتبار حساب تمام شده است.")
            print("     هشدارها ارسال **نخواهند شد**. حساب را شارژ کنید:")
            print("     https://kavenegar.com/panel/")
            return 3
        if credit is not None and credit < 5000:
            print("  ⚠️ اعتبار کم است. برای چند هشدار کافی است ولی شارژ کنید.")

        # بررسی انقضای حساب — مهم است چون ارسال را متوقف می‌کند
        if hasattr(alerter, "expiry_info"):
            exp = alerter.expiry_info()
            if exp and exp.get("expired"):
                print()
                print(f"  ⛔️ حساب کاوه‌نگار شما در تاریخ "
                      f"{exp['date']:%Y-%m-%d} منقضی شده "
                      f"({abs(exp['days_left'])} روز پیش).")
                print("     با تاریخ گذشته، ارسال پیامک ممکن است کار نکند.")
                print("     حساب را تمدید کنید: https://kavenegar.com/panel/")
                print("     (ادامه می‌دهیم تا خودتان ببینید ارسال کار می‌کند یا نه)")
            elif exp and exp.get("days_left") is not None and exp["days_left"] <= 14:
                print(f"  ⚠️ حساب در {exp['days_left']} روز منقضی می‌شود "
                      f"({exp['date']:%Y-%m-%d}). تمدید کنید.")
            if credit is None:
                print(f"  ⚠️ اعتبار خوانده نشد: {alerter.last_error}")

    # --- مرحله ۲: ارسال واقعی ---
    print()
    print("  ── مرحله ۲: ارسال پیام آزمایشی ──")
    ok = alerter.send("آزمون ربات سیگنال ترید. اگر این پیام را دیدید، پیامک کار می‌کند.")
    if ok:
        print("  ✅ پیامک ارسال شد. گوشی خود را بررسی کنید.")
        return 0

    print(f"  ⛔️ ارسال ناموفق: {getattr(alerter, 'last_error', 'دلیل نامشخص')}")
    status = getattr(alerter, "last_status", None)
    print()
    print("  ── راهنمای رفع ──")
    tips = {
        412: [
            "در پنل کاوه‌نگار، بخش «خطوط» یک شماره اضافه کنید",
            "یا اگر خط دارید، شماره‌اش را در config.json بگذارید: \"sms_sender\": \"10004346\"",
        ],
        411: ["شماره‌ی گیرنده اشتباه است. شکل درست: 09121234567"],
        418: ["اعتبار حساب کافی نیست. از پنل شارژ کنید."],
        401: ["کلید API اشتباه است. از پنل کاوه‌نگار دوباره کپی کنید."],
        403: ["کلید API معتبر نیست."],
        426: ["سرویس موقتاً در دسترس نیست. چند دقیقه بعد دوباره امتحان کنید."],
    }
    for line in tips.get(status, [
        "کلید API و شماره‌ی گیرنده را بررسی کنید",
        "شماره‌ی گیرنده در پنل کاوه‌نگار تأیید شده باشد",
        "اعتبار حساب را بررسی کنید",
    ]):
        print(f"   • {line}")
    return 1
