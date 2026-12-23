# -*- coding: utf-8 -*-
"""
پایش پوزیشن — هشدار وقتی معامله به حد ضرر یا حد سود رسید.

مسئله‌ای که حل می‌کند:
    ربات فقط لحظه‌ی ورود سیگنال می‌دهد. ولی پول واقعی بین ورود و خروج
    در خطر است. اگر حد ضرر بخورد و شما خبر نداشته باشید، همان حد ضرری
    که قرار بود ۲٪ باشد ممکن است ۱۰٪ شود. این ماژول دقیقاً همان لحظه
    که قیمت به مرزها می‌رسد به شما خبر می‌دهد.

نکته‌ی امنیتی مهم:
    این ماژول به حساب صرافی شما وصل نمی‌شود و هیچ سفارشی ثبت یا لغو نمی‌کند.
    فقط قیمت را می‌خواند و پیام می‌فرستد. یعنی حتی اگر ربات خراب شود،
    نمی‌تواند به دارایی شما دست بزند.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

try:
    from .config import IRAN_TZ
except ImportError:  # اجرای مستقیم فایل
    from config import IRAN_TZ  # type: ignore


# ----------------------------------------------------------------------------
# ساختار پوزیشن
# ----------------------------------------------------------------------------


@dataclass
class Position:
    """پوزیشنی که ربات آن را برای شما پیگیری می‌کند (فقط یادداشت، نه سفارش)."""

    pair: str
    entry: float
    stop: float
    target: float
    qty: float
    risk_amount: float
    opened_ts: int                      # میلی‌ثانیه
    hold_days: int = 20
    # تعداد کندل مجاز برای نگه‌داری. اگر صفر باشد، از hold_days استفاده می‌شود.
    # این فیلد برای تایم‌فریم‌های غیرروزانه لازم است.
    hold_bars: int = 0
    # طول هر کندل به دقیقه (۱ روزه = ۱۴۴۰). برای تبدیل کندل به روز.
    bar_minutes: int = 1440
    base: str = ""
    status: str = "open"                # open | closed
    exit_price: float = 0.0
    exit_reason: str = ""
    closed_ts: int = 0
    r_final: float = 0.0
    pnl: float = 0.0
    # برای جلوگیری از ارسال هشدار تکراری
    alerts_sent: List[str] = field(default_factory=list)

    # ------------------------------------------------------------------ کمکی
    @property
    def stop_dist(self) -> float:
        return abs(self.entry - self.stop)

    def days_held(self, now_ms: Optional[int] = None) -> float:
        now_ms = now_ms or int(time.time() * 1000)
        return (now_ms - self.opened_ts) / 86_400_000.0

    def r_multiple(self, price: float) -> float:
        """سود/زیان لحظه‌ای بر حسب واحد ریسک."""
        if self.stop_dist <= 0:
            return 0.0
        return (price - self.entry) / self.stop_dist

    def alert_key(self, kind: str) -> str:
        return f"{kind}:{self.pair}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Position":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


# ----------------------------------------------------------------------------
# نتیجه‌ی هر بررسی
# ----------------------------------------------------------------------------


@dataclass
class PositionAlert:
    kind: str          # stopped | targeted | time_exit | near_target | near_stop
    position: Position
    price: float
    message: str


def _fa(n: float, digits: int = 0) -> str:
    d = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
    return f"{n:,.{digits}f}".translate(d)


# ----------------------------------------------------------------------------
# هسته‌ی پایش
# ----------------------------------------------------------------------------


class PositionMonitor:
    """
    پوزیشن‌ها را با قیمت لحظه‌ای می‌سنجد و رویدادها را برمی‌گرداند.

    این کلاس هیچ‌چیز را ارسال نمی‌کند؛ فقط می‌گوید چه اتفاقی افتاده.
    ارسال پیام کار لایه‌ی بالاتر (ربات) است. این‌طور مستقل قابل تست است.
    """

    def __init__(self, near_target_pct: float = 1.0, near_stop_pct: float = 1.0,
                 fee_pct: float = 0.7):
        # فاصله‌ای که «نزدیک شدن» به مرز شمرده می‌شود (درصد)
        self.near_target_pct = near_target_pct
        self.near_stop_pct = near_stop_pct
        # کارمزد رفت‌وبرگشت برای محاسبه‌ی سود/زیان خالص در پیام هشدار
        self.fee_pct = fee_pct

    def evaluate(
        self,
        pos: Position,
        price: float,
        now_ms: Optional[int] = None,
        first_bar_after_entry: bool = True,
    ) -> Optional[PositionAlert]:
        """
        وضعیت یک پوزیشن را می‌سنجد.

        قیمت‌ها روی قیمت بسته‌شدن کندل روزانه سنجیده می‌شوند (نه قیمت لحظه‌ای
        نوسانی)، چون استراتژی روزانه است. ولی هشدار «نزدیک شدن» روی قیمت
        لحظه‌ای داده می‌شود تا وقت داشته باشید.
        """
        if pos.status != "open" or price <= 0:
            return None

        now_ms = now_ms or int(time.time() * 1000)
        days = pos.days_held(now_ms)
        r_now = pos.r_multiple(price)

        # سقف نگه‌داری: اگر hold_bars تعیین شده باشد، بر اساس کندل شمرده
        # می‌شود؛ وگرنه بر اساس روز. این‌طور تایم‌فریم‌های غیرروزانه هم
        # درست کار می‌کنند.
        if pos.hold_bars and pos.hold_bars > 0:
            held_limit = True
            held_display = f"{pos.hold_bars} کندل"
            if pos.bar_minutes > 0:
                limit_days = pos.hold_bars * pos.bar_minutes / 1440.0
                held_limit = days >= limit_days
                held_display = f"{limit_days:.0f} روز ({pos.hold_bars} کندل)"
        else:
            held_limit = days >= pos.hold_days
            held_display = f"{pos.hold_days} روز"

        # ---------------- ۱. حد ضرر ----------------
        if price <= pos.stop:
            if pos.alert_key("stopped") in pos.alerts_sent:
                return None
            pos.alerts_sent.append(pos.alert_key("stopped"))
            # کارمزد رفت‌وبرگشت روی زیان اضافه می‌شود
            fee = pos.entry * pos.qty * (self.fee_pct / 100.0)
            pnl = (price - pos.entry) * pos.qty - fee
            msg = "\n".join([
                "🔴 <b>حد ضرر فعال شد</b>",
                f"<code>{pos.pair}</code>",
                "",
                f"قیمت به حد ضرر رسید: <code>{price:,.6g}</code>",
                f"ورود: {pos.entry:,.6g}   |   حد ضرر: {pos.stop:,.6g}",
                "",
                f"زیان این معامله: <b>{_fa(abs(pnl))}</b> "
                f"({_fa(abs(r_now * 100))}٪ از ریسک تعیین‌شده)",
                "",
                "✅ <b>سفارش فروش با حد ضرر شما باید همین حالا اجرا شده باشد.</b>",
                "این زیان بخشی از طرح بود، نه اشتباه. همان ریسکی است که از قبل پذیرفتید.",
                "",
                "⚠️ حالا <b>وارد معامله‌ی جدید نشوید</b> تا ۲۴ ساعت بگذرد. "
                "انتقام‌گیری از بازار بزرگ‌ترین قاتل حساب‌های کوچک است.",
            ])
            return PositionAlert("stopped", pos, price, msg)

        # ---------------- ۲. حد سود ----------------
        if price >= pos.target:
            if pos.alert_key("targeted") in pos.alerts_sent:
                return None
            pos.alerts_sent.append(pos.alert_key("targeted"))
            fee = pos.entry * pos.qty * (self.fee_pct / 100.0)
            pnl = (price - pos.entry) * pos.qty - fee
            msg = "\n".join([
                "🟢 <b>حد سود فعال شد</b>",
                f"<code>{pos.pair}</code>",
                "",
                f"قیمت به حد سود رسید: <code>{price:,.6g}</code>",
                f"ورود: {pos.entry:,.6g}   |   حد سود: {pos.target:,.6g}",
                "",
                f"سود این معامله: <b>{_fa(abs(pnl))}</b>",
                f"معادل <b>{r_now:+.2f}R</b> (هر R = {_fa(pos.risk_amount)})",
                "",
                "✅ <b>سفارش فروش با حد سود شما باید همین حالا اجرا شده باشد.</b>",
                "",
                "📌 این سود را <b>دوباره وارد معامله‌ی بعدی نکنید</b>. "
                "بگذارید سرمایه‌ی پایه بزرگ شود؛ این تنها راه رشد واقعی است.",
            ])
            return PositionAlert("targeted", pos, price, msg)

        # ---------------- ۳. خروج زمانی ----------------
        if held_limit:
            if pos.alert_key("time_exit") in pos.alerts_sent:
                return None
            pos.alerts_sent.append(pos.alert_key("time_exit"))
            msg = "\n".join([
                "⏰ <b>زمان نگه‌داری تمام شد</b>",
                f"<code>{pos.pair}</code>",
                "",
                f"{_fa(days, 1)} روز از ورود گذشته (سقف {held_display}).",
                f"قیمت فعلی: <code>{price:,.6g}</code>   |   ورود: {pos.entry:,.6g}",
                f"سود/زیان فعلی: <b>{r_now:+.2f}R</b>",
                "",
                "استراتژی برای این معامله خروج زمانی تعیین کرده است.",
                "<b>پیشنهاد: موقعیت را ببندید و سرمایه را آزاد کنید</b> "
                "تا برای سیگنال بعدی آماده باشد.",
                "",
                "(حد ضرر و حد سود شما همچنان فعال‌اند؛ اگر می‌خواهید بمانند، "
                "کاری لازم نیست.)",
            ])
            return PositionAlert("time_exit", pos, price, msg)

        # ---------------- ۴. نزدیک شدن به حد سود ----------------
        to_target_pct = (pos.target - price) / price * 100
        if 0 < to_target_pct <= self.near_target_pct:
            if pos.alert_key("near_target") not in pos.alerts_sent:
                pos.alerts_sent.append(pos.alert_key("near_target"))
                msg = "\n".join([
                    "🎯 <b>نزدیک حد سود</b>",
                    f"<code>{pos.pair}</code>",
                    "",
                    f"قیمت فعلی {price:,.6g} — فقط <b>{to_target_pct:.2f}٪</b> "
                    f"تا حد سود {pos.target:,.6g} فاصله است.",
                    f"سود فعلی: <b>{r_now:+.2f}R</b>",
                    "",
                    "هیچ کاری لازم نیست. سفارش حد سود شما باید ثبت شده باشد.",
                    "اگر ثبت نشده، همین حالا ثبتش کنید.",
                ])
                return PositionAlert("near_target", pos, price, msg)

        # ---------------- ۵. نزدیک شدن به حد ضرر ----------------
        to_stop_pct = (price - pos.stop) / price * 100
        if 0 < to_stop_pct <= self.near_stop_pct:
            if pos.alert_key("near_stop") not in pos.alerts_sent:
                pos.alerts_sent.append(pos.alert_key("near_stop"))
                msg = "\n".join([
                    "⚠️ <b>نزدیک حد ضرر</b>",
                    f"<code>{pos.pair}</code>",
                    "",
                    f"قیمت فعلی {price:,.6g} — فقط <b>{to_stop_pct:.2f}٪</b> "
                    f"تا حد ضرر {pos.stop:,.6g} فاصله است.",
                    f"زیان فعلی: <b>{r_now:+.2f}R</b>",
                    "",
                    "سفارش حد ضرر شما باید ثبت شده باشد و خودش اجرا شود.",
                    "❌ <b>حد ضرر را جابه‌جا نکنید</b> و پایین‌تر نبرید. "
                    "با این کار کل محاسبه‌ی ریسک بی‌معنا می‌شود.",
                ])
                return PositionAlert("near_stop", pos, price, msg)

        return None

    # ------------------------------------------------------------------ دسته‌ای
    def evaluate_all(
        self,
        positions: List[Position],
        price_lookup: Callable[[str], Optional[float]],
        now_ms: Optional[int] = None,
    ) -> Tuple[List[PositionAlert], Dict[str, Optional[float]]]:
        """
        همه‌ی پوزیشن‌های باز را می‌سنجد.

        نکته‌ی مهم: **اول همه‌ی قیمت‌ها خوانده می‌شوند، بعد سنجش انجام
        می‌شود.** چرا؟ چون هر درخواست قیمت حدود ۱.۳ ثانیه طول می‌کشد.
        اگر قیمت را در لحظه‌ی رسیدن به هر پوزیشن می‌خواندیم، پوزیشن پنجم
        با قیمتی ۵ ثانیه قدیمی‌تر از پوزیشن اول سنجیده می‌شد. با خواندن
        دسته‌ای، همه با یک تصویر لحظه‌ای یکسان سنجیده می‌شوند.
        """
        open_positions = [p for p in positions if p.status == "open"]
        prices: Dict[str, Optional[float]] = {}

        # مرحله ۱: خواندن همه‌ی قیمت‌های لازم (هر نماد یک‌بار)
        for pos in open_positions:
            if pos.pair in prices:
                continue
            try:
                prices[pos.pair] = price_lookup(pos.pair)
            except Exception:
                prices[pos.pair] = None

        # مرحله ۲: سنجش با تصویر لحظه‌ای ثابت
        alerts: List[PositionAlert] = []
        for pos in open_positions:
            p = prices.get(pos.pair)
            if p is None or p <= 0:
                continue
            a = self.evaluate(pos, p, now_ms=now_ms)
            if a:
                alerts.append(a)
        return alerts, prices


# ----------------------------------------------------------------------------
# متن وضعیت پوزیشن‌ها
# ----------------------------------------------------------------------------


def positions_message(positions: List[Position],
                      prices: Dict[str, Optional[float]],
                      unit_label: str = "تومان") -> str:
    open_pos = [p for p in positions if p.status == "open"]
    closed = [p for p in positions if p.status == "closed"]
    lines = ["📌 <b>پوزیشن‌های من</b>", "─" * 28]

    if not open_pos:
        lines.append("هیچ پوزیشن بازی ندارید.")
    else:
        for p in open_pos:
            cur = prices.get(p.pair)
            lines.append(f"<b>{p.pair}</b>")
            lines.append(f"  ورود {p.entry:,.6g}  |  حد ضرر {p.stop:,.6g}  |  هدف {p.target:,.6g}")
            if cur:
                r = p.r_multiple(cur)
                lines.append(f"  قیمت فعلی {cur:,.6g}  →  <b>{r:+.2f}R</b>")
            lines.append(f"  {p.days_held():.0f} روز از {p.hold_days} روز نگه‌داری")
            lines.append("")

    if closed:
        wins = [p for p in closed if p.pnl > 0]
        lines += [
            "─" * 28,
            f"<b>بسته‌شده ({len(closed)} معامله)</b>",
            f"  برد: {len(wins)}   |   باخت: {len(closed) - len(wins)}",
            f"  مجموع: <b>{_fa(sum(p.pnl for p in closed))} {unit_label}</b>",
        ]

    lines += [
        "─" * 28,
        "⚠️ این ربات به حساب صرافی شما وصل نیست. این‌ها فقط یادداشت‌های "
        "خود ربات‌اند و سفارشی ثبت یا لغو نمی‌شود.",
    ]
    return "\n".join(lines)
