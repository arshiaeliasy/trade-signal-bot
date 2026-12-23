# -*- coding: utf-8 -*-
"""
ساخت متن پیام‌های فارسی ربات.

همه‌ی اعداد از طریق ماژول money در یک واحد پول واحد نمایش داده می‌شوند
(تومان اگر سرمایه تومانی باشد) تا هیچ‌وقت عدد اشتباه برچسب نخورد.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Sequence

from .config import IRAN_TZ
from .money import Quote
from .strategy import SignalPlan

FA_DIGITS = str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬")
BAR = "─" * 28


# ----------------------------------------------------------------------------
# کمک‌تابع‌های عددی
# ----------------------------------------------------------------------------


def fa(n: Optional[float]) -> str:
    if n is None:
        return "—"
    return f"{n:,.0f}".translate(FA_DIGITS)


def fa_float(n: Optional[float], digits: int = 2) -> str:
    if n is None:
        return "—"
    return f"{n:,.{digits}f}".translate(FA_DIGITS)


def price(x: Optional[float]) -> str:
    """قیمت واحد ارز را با رقم اعشار مناسب نمایش می‌دهد."""
    if x is None:
        return "—"
    ax = abs(x)
    if ax >= 1_000_000:
        s = f"{x:,.0f}"
    elif ax >= 1000:
        s = f"{x:,.2f}"
    elif ax >= 1:
        s = f"{x:,.4f}"
    elif ax >= 0.01:
        s = f"{x:,.6f}"
    else:
        s = f"{x:.8f}"
    return s.translate(FA_DIGITS)


def qty_str(x: Optional[float]) -> str:
    if x is None:
        return "—"
    if x >= 100_000:
        s = f"{x:,.0f}"
    elif x >= 1000:
        s = f"{x:,.2f}"
    elif x >= 1:
        s = f"{x:,.4f}"
    else:
        s = f"{x:.8f}"
    return s.translate(FA_DIGITS)


def pct(x: Optional[float], digits: int = 2) -> str:
    return fa_float(x, digits) + "٪"


def esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def now_iran() -> str:
    return datetime.now(IRAN_TZ).strftime("%Y-%m-%d %H:%M")


def progress_bar(confidence: int, width: int = 10) -> str:
    filled = max(0, min(width, round(confidence / 100 * width)))
    return "▰" * filled + "▱" * (width - filled)


# ----------------------------------------------------------------------------
# تبدیل‌های وابسته به واحد پول
# ----------------------------------------------------------------------------


def m_price(plan: SignalPlan, field: str, q: Quote) -> Optional[float]:
    """قیمت‌های پلن (ورود/حد ضرر/هدف/قیمت لحظه‌ای) در واحد نمایش."""
    return q.to_display(getattr(plan, field, None))


def _size_fields(plan: SignalPlan, capital: float, q: Quote):
    """
    اعداد پلن را به واحد نمایش تبدیل می‌کند.

    plan.qty بر حسب «ارز پایه» است و ربطی به واحد پول ندارد.
    plan.notional = qty × قیمت ، پس بر حسب واحد قیمتِ صرافی است.
    plan.risk_amount و fee_amount هم همین‌طور.
    """
    if q.unit == "toman":
        t = (lambda v: v * q.usd_irt) if (q.pair_in_usd and q.usd_irt) else (lambda v: v)
    else:
        t = (lambda v: v / q.usd_irt) if (not q.pair_in_usd and q.usd_irt) else (lambda v: v)
    return t(plan.notional), t(plan.risk_amount), t(plan.fee_amount), capital


def _money_line(label: str, amount_display: float, q: Quote, bold: bool = False) -> List[str]:
    val = f"<b>{fa(amount_display)} {q.unit_label}</b>" if bold else f"{fa(amount_display)} {q.unit_label}"
    out = [f"  {label}: {val}"]
    alt = q.alt_value(amount_display)
    if alt is not None:
        out.append(f"  معادل: {fa(alt)} {q.alt_label()}")
    return out


# ----------------------------------------------------------------------------
# سیگنال خرید
# ----------------------------------------------------------------------------


def buy_message(plan: SignalPlan, capital: float, q: Quote,
                live_price: Optional[float] = None,
                drift_warning: Optional[str] = None,
                price_age: Optional[str] = None) -> str:
    entry, stop, target = m_price(plan, "entry", q), m_price(plan, "stop", q), m_price(plan, "target", q)
    stop_dist = abs(plan.entry - plan.stop)
    stop_pct = stop_dist / plan.entry * 100 if plan.entry else 0.0
    target_pct = (plan.target - plan.entry) / plan.entry * 100 if plan.entry else 0.0

    notional, risk_disp, fee_disp, cap = _size_fields(plan, capital, q)

    # سود خالص در حد سود، منهای کارمزد رفت‌وبرگشت
    gross_gain_raw = plan.qty * (plan.target - plan.entry)
    if q.unit == "toman" and q.pair_in_usd and q.usd_irt:
        gain_disp = gross_gain_raw * q.usd_irt - fee_disp
    elif q.unit == "usd" and not q.pair_in_usd and q.usd_irt:
        gain_disp = gross_gain_raw / q.usd_irt - fee_disp
    else:
        gain_disp = gross_gain_raw - fee_disp

    lines: List[str] = [
        "🟢 <b>سیگنال خرید</b>",
        f"<code>{esc(plan.symbol)}</code>  |  {now_iran()}",
        BAR,
    ]

    # هشدار برای تایم‌فریم‌های nets-losing (۱ ساعته)
    if plan.interval == "1h":
        lines += [
            "🚨 <b>هشدار ریسک بالا — تایم‌فریم ۱ ساعته</b>",
            "<i>آزمون روی داده‌ی واقعی والکس نشان داد که سیگنال‌های ساعتی "
            "بعد از کارمزد زیان‌ده هستند (میانه −۴.۴٪، ۰ از ۴ نماد سودده، "
            "کارمزد ۳.۴٪). این تایم‌فریم برای ترید بلندمدت توصیه نمی‌شود.</i>",
            BAR,
        ]

    # محافظ قیمت کهنه — اگر قیمت بازار از لحظه‌ی سیگنال دور شده باشد
    if drift_warning:
        lines += [
            "🚫 <b>این سیگنال را دنبال نکنید</b>",
            f"<i>{esc(drift_warning)}</i>",
            BAR,
        ]

    if live_price and plan.entry > 0:
        d = (live_price - plan.entry) / plan.entry * 100.0
        age_s = f"  ({esc(price_age)})" if price_age else ""
        lines.append(
            f"📡 قیمت بازار همین حالا: <code>{price(q.to_display(live_price))}</code> "
            f"{q.unit_label}  ({pct(d)} نسبت به لحظه‌ی سیگنال){age_s}"
        )
        lines.append(BAR)

    lines += [
        f"💰 <b>قیمت ورود:</b>  <code>{price(entry)}</code> {q.unit_label}",
        f"🛑 <b>حد ضرر:</b>    <code>{price(stop)}</code> {q.unit_label}   ({pct(stop_pct)} پایین‌تر)",
        f"🎯 <b>حد سود:</b>    <code>{price(target)}</code> {q.unit_label}   ({pct(target_pct)} بالاتر)",
        f"⚖️ نسبت سود به زیان: <b>{fa_float(plan.rr, 2)}</b> به ۱",
        BAR,
        "<b>حجم پیشنهادی</b>",
        f"  مقدار ارز: <code>{qty_str(plan.qty)}</code> {esc(plan.base or q.base)}",
        f"  ارزش سفارش: <b>{fa(notional)} {q.unit_label}</b>",
    ]
    alt_notional = q.alt_value(notional)
    if alt_notional is not None:
        lines.append(f"  معادل: {fa(alt_notional)} {q.alt_label()}")
    lines.append(f"  کارمزد تخمینی رفت‌وبرگشت: {fa(fee_disp)} {q.unit_label}")
    lines.append(BAR)

    lines.append("<b>اگر حد ضرر بخورد</b>")
    lines += _money_line("زیان", risk_disp, q, bold=True)
    lines.append(f"  یعنی {pct(risk_disp / cap * 100)} از سرمایه‌ی شما")
    lines.append(BAR)

    lines.append("<b>اگر حد سود بخورد</b>")
    lines += _money_line("سود خالص (پس از کارمزد)", gain_disp, q, bold=True)
    lines.append(BAR)

    lines += [
        "<b>وضعیت تحلیل</b>",
        f"  روند: {esc(plan.trend)}   |   RSI: {fa_float(plan.rsi_value, 1)}",
        f"  نوسان روزانه: {pct(plan.atr_pct)}",
        f"  اطمینان الگو: {progress_bar(plan.confidence)} {fa(plan.confidence)}٪",
        f"  حداکثر زمان نگه‌داری: {fa(plan.hold_days)} روز",
        BAR,
        f"📋 <i>{esc(plan.reason)}</i>",
        "",
        "<b>سفارش را چطور بگذارید</b>",
        "۱. سفارش <b>خرید با قیمت بازار</b> به اندازه‌ی حجم بالا ثبت کنید.",
        "۲. بلافاصله سفارش <b>فروش با حد ضرر</b> روی عدد حد ضرر بگذارید.",
        "۳. سفارش <b>فروش با حد سود</b> روی عدد حد سود بگذارید.",
        "۴. اگر پس از چند روز نه حد ضرر خورد و نه حد سود، موقعیت را ببندید.",
        "",
        "⚠️ <b>یادآوری:</b> این یک تحلیل الگوریتمی است، نه تضمین سود. "
        "همیشه حد ضرر را ثبت کنید و بیش از درصد تعیین‌شده ریسک نکنید.",
    ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# پیام «فعلاً صبر کن»
# ----------------------------------------------------------------------------


def wait_message(plan: SignalPlan, capital: float, q: Quote) -> str:
    lines = [
        "⏸ <b>سیگنال خرید صادر نشد</b>",
        f"<code>{esc(plan.symbol)}</code>  |  {now_iran()}",
        BAR,
        f"قیمت فعلی: <code>{price(m_price(plan, 'price', q))}</code> {q.unit_label}",
        f"وضعیت روند: {esc(plan.trend)}   |   RSI: {fa_float(plan.rsi_value, 1)}",
        f"نوسان روزانه: {pct(plan.atr_pct)}",
        BAR,
        "<b>چرا وارد نمی‌شویم:</b>",
    ]
    for b in plan.blockers:
        lines.append(f"• {esc(b)}")
    if not plan.blockers:
        lines.append("• شرایط ورود کامل نشده است")
    lines += [
        BAR,
        "<i>صبر نکردن و ورود بی‌دلیل، بیشترین زیان را به معامله‌گران تازه‌کار می‌زند. "
        "نبودِ سیگنال هم یک تصمیم است.</i>",
    ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# خلاصه‌ی اسکن
# ----------------------------------------------------------------------------


def summary_message(ready: Sequence[SignalPlan], waiting: Sequence[SignalPlan],
                    errors: Sequence[str], capital: float,
                    exchange_name: str, refreshed: str,
                    q: Optional[Quote] = None,
                    stream=None, market: Optional[dict] = None) -> str:
    title = "📊 <b>اسکن بازار</b>"
    if stream is not None:
        title = f"📊 <b>اسکن بازار</b> — جریان «{esc(stream.name)}» ({esc(stream.interval)})"
    lines = [title, f"{esc(exchange_name)}  |  {refreshed}", BAR]

    # خلاصه‌ی پوشش بازار
    if market:
        lines.append(
            f"کل بازار: <b>{fa(market.get('tradable', 0))}</b> نماد واجد شرایط  |  "
            f"بررسی‌شده: <b>{fa(market.get('scanned', 0))}</b>"
        )
        if market.get("elapsed"):
            lines.append(f"⏱ زمان اسکن: {fa_float(market['elapsed'], 0)} ثانیه")
        lines.append("")

    lines.append(f"سرمایه‌ی تنظیم‌شده: <b>{fa(capital)} تومان</b>")
    lines.append("")

    if ready:
        n = len(ready)
        lines.append(f"✅ <b>{fa(n)} فرصت آماده‌ی ورود"
                     + (" (بهترین‌ها)" if n >= 3 else "") + ":</b>")
        lines.append("")
        for i, p in enumerate(ready, 1):
            unit = q.unit_label if q else ""
            e = price(q.to_display(p.entry)) if q else price(p.entry)
            s = price(q.to_display(p.stop)) if q else price(p.stop)
            t = price(q.to_display(p.target)) if q else price(p.target)
            lines.append(f"<b>{fa(i)}. <code>{esc(p.symbol)}</code></b>")
            lines.append(f"   ورود {e}  |  حد ضرر {s}  |  هدف {t} {unit}")
            lines.append(f"   R:R <b>{fa_float(p.rr, 1)}</b>  |  "
                         f"اطمینان <b>{fa(p.confidence)}٪</b>  |  "
                         f"نوسان {pct(p.atr_pct)}")
            if p.rsi_value is not None:
                lines.append(f"   RSI {fa_float(p.rsi_value, 1)}  |  {esc(p.trend)}")
            lines.append("")
        lines.append("<i>این‌ها بهترین‌های کل بازار در این لحظه‌اند. "
                     "قبل از ورود، حتماً حد ضرر را ثبت کنید.</i>")
        lines.append("")
        lines.append("برای جزئیات کامل و حجم سفارش: /signal")
    else:
        lines.append("⏸ <b>هیچ نمادی شرایط ورود کامل ندارد.</b>")
        lines.append("")

    if waiting:
        lines.append(f"⏳ نزدیک‌ترین‌ها به ورود ({fa(len(waiting))} نماد):")
        for p in waiting[:8]:
            why = p.blockers[0] if p.blockers else "شرایط کامل نیست"
            lines.append(f"  • <code>{esc(p.symbol)}</code> — {esc(why[:68])}")
        lines.append("")

    if errors:
        lines.append(f"⚠️ {fa(len(errors))} نماد بررسی نشد:")
        for e in errors[:5]:
            lines.append(f"  • {esc(str(e)[:100])}")
        if len(errors) > 5:
            lines.append(f"  <i>و {fa(len(errors) - 5)} مورد دیگر</i>")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# خوش‌آمد
# ----------------------------------------------------------------------------


def welcome_message(user_id: int, capital: float, exchange_name: str,
                    pairs: Sequence[str], monitor_interval: int = 30) -> str:
    return "\n".join([
        "👋 <b>ربات سیگنال ترید</b>",
        BAR,
        f"صرافی: <b>{esc(exchange_name)}</b>",
        f"نمادهای فعال: {esc('، '.join(pairs))}",
        f"سرمایه‌ی تنظیم‌شده: <b>{fa(capital)} تومان</b>",
        BAR,
        "<b>دستورها</b>",
        "/signal — تحلیل فوری و سیگنال خرید/صبر",
        "/scan — اسکن همه‌ی نمادها با هم",
        "/positions — پوزیشن‌های باز و نتیجه‌ی لحظه‌ای",
        "/close — بستن یک پوزیشن (نمونه: /close BTCIRT)",
        "/monitor — بررسی فوری حد ضرر/حد سود؛ on و off برای روشن/خاموش",
        "/mablagh — تغییر مبلغ سرمایه (نمونه: /mablagh 5m)",
        "/capital — نمایش تنظیمات فعلی",
        "/status — وضعیت ربات و معاملات باز",
        "/doctor — تشخیص سلامت و اتصال‌ها (اگر مشکلی دیدید، این را بزنید)",
        "/tune — نتیجه‌ی آزمون استراتژی روی داده‌ی تاریخی",
        "/help — همین راهنما",
        BAR,
        "🔔 <b>هشدار خودکار:</b> ربات هر "
        f"{fa(monitor_interval)} دقیقه قیمت پوزیشن‌های باز شما را بررسی می‌کند و "
        "به‌محض رسیدن به حد ضرر یا حد سود، فوراً پیام می‌دهد. "
        "این‌طور اشتباهی حد ضرر را جابه‌جا نمی‌کنید.",
        f"آیدی عددی شما: <code>{user_id}</code>",
        "آن را در <code>config.json</code> در کلید <code>telegram_user_id</code> بگذارید "
        "تا فقط خودتان به ربات دسترسی داشته باشید.",
        BAR,
        "⚠️ این ربات <b>تضمین سود نمی‌دهد</b>. سیگنال‌ها خروجی یک الگوریتم با قواعد ثابت‌اند. "
        "مسئولیت هر معامله با خود شماست و همیشه حد ضرر بگذارید.",
    ])
