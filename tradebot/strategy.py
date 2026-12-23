# -*- coding: utf-8 -*-
"""
منطق سیگنال‌دهی — مستقل از ربات و صرافی.

این ماژول «مغز» سیستم است. هیچ وابستگی به تلگرام یا نوبیتکس ندارد،
پس می‌توان آن را جداگانه و روی داده‌ی تاریخی تست کرد.

استراتژی (تایم‌فریم روزانه، فقط خرید):
  فیلتر ۱ — روند: EMA(20) بالای EMA(50)  ->  بازار در روند صعودی است
  فیلتر ۲ — مومنتوم: RSI(14) بین 45 و 68   ->  نه در اشباع خرید، نه در سقوط آزاد
  فیلتر ۳ — نوسان: ATR(14)/قیمت > حداقل   ->  حرکت به‌اندازه‌ای هست که سود پوشش هزینه شود
  تریگر   — کندل روزانه بالای EMA(20) بسته شود

مدیریت خروج (بر پایه نوسان، نه عدد دلبخواه):
  حد ضرر  = ورود − ۲ × ATR
  حد سود  = ورود + ۳ × ATR   (نسبت سود به زیان ۱.۵)
  خروج زمانی = اگر پس از N روز نه حد ضرر و نه حد سود خورد، بسته شود
  تریلینگ   = پس از ۱.۵R سود، حد ضرر به نقطه‌ی سربه‌سر منتقل می‌شود
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence


# ----------------------------------------------------------------------------
# اندیکاتورها
# ----------------------------------------------------------------------------


def sma(values: Sequence[float], period: int) -> List[Optional[float]]:
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0:
        return out
    run = 0.0
    for i, v in enumerate(values):
        run += v
        if i >= period:
            run -= values[i - period]
        if i >= period - 1:
            out[i] = run / period
    return out


def ema(values: Sequence[float], period: int) -> List[Optional[float]]:
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    k = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, n):
        prev = values[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> List[Optional[float]]:
    """شاخص قدرت نسبی (Wilder)."""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    ag, al = gains / period, losses / period
    out[period] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(period + 1, n):
        d = values[i] - values[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def atr(highs, lows, closes, period: int = 14) -> List[Optional[float]]:
    """میانگین دامنه واقعی (Wilder)."""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    trs: List[Optional[float]] = [None] * n
    for i in range(1, n):
        trs[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
    first = sum(trs[1 : period + 1]) / period
    out[period] = first
    prev = first
    for i in range(period + 1, n):
        prev = (prev * (period - 1) + trs[i]) / period
        out[i] = prev
    return out


# ----------------------------------------------------------------------------
# ساختار داده
# ----------------------------------------------------------------------------


@dataclass
class Candle:
    ts: int          # میلی‌ثانیه
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass
class StrategyParams:
    # --- فیلترهای ورود ---
    ema_fast: int = 20
    ema_slow: int = 50
    rsi_period: int = 14
    rsi_min: float = 45.0
    rsi_max: float = 68.0
    atr_period: int = 14
    min_atr_pct: float = 0.0        # ۰ = بدون فیلتر. روی داده‌ی روزانه‌ی کریپتو
                                    # نوسان تقریباً همیشه بالای ۴٪ است، پس این
                                    # فیلتر عملاً چیزی حذف نمی‌کند.

    # --- مدیریت خروج (بر پایه‌ی ATR) ---
    # مقادیر پیش‌فرض از جست‌وجوی پارامترها روی ۴ نماد و ~۷ سال داده آمدند.
    # حد ضرر پهن (۳ ATR) نویز روزانه را تحمل می‌کند؛ هدف ۶ ATR نسبت ۱:۲ می‌دهد.
    atr_stop_mult: float = 3.0
    atr_target_mult: float = 6.0
    max_hold_days: int = 20         # خروج زمانی اگر نه حد ضرر و نه حد سود خورد
    breakeven_at_r: float = 1.5     # انتقال حد ضرر به سربه‌سر پس از این مقدار R

    # --- هزینه ---
    # کارمزد رفت‌وبرگشت کامل (خرید + فروش) به درصد.
    # این عدد بیشترین اثر را روی نتیجه دارد؛ با احتیاط واردش کنید.
    # جست‌وجوی پارامترها نشان داد استراتژی حدود ۱٪ کارمزد رفت‌وبرگشت
    # به نقطه‌ی سربه‌سر می‌رسد.
    fee_pct: float = 0.7

    def fee_side(self) -> float:
        """کارمزد یک طرف (کسر)، برای استفاده در فرمول‌ها."""
        return self.fee_pct / 200.0


@dataclass
class SignalPlan:
    """پلن معامله‌ای که به کاربر نمایش داده می‌شود."""
    symbol: str
    action: str                 # BUY | WAIT | EXIT
    reason: str
    price: float
    entry: float
    stop: float
    target: float
    atr: float
    rr: float
    risk_pct: float
    confidence: int = 0
    blockers: List[str] = field(default_factory=list)
    hold_days: int = 20
    trend: str = ""
    rsi_value: Optional[float] = None
    atr_pct: float = 0.0
    # اعداد بعد از اعمال سرمایه پر می‌شوند
    qty: float = 0.0
    notional: float = 0.0
    risk_amount: float = 0.0
    fee_amount: float = 0.0
    # ارز پایه‌ی جفت‌ارز (BTC در BTCIRT) — برای نمایش «مقدار ارز»
    base: str = ""
    # تایم‌فریم این سیگنال (1d، 4h، ...) — برای نمایش و پایش
    interval: str = "1d"
    # زمان بسته‌شدن کندلی که سیگنال روی آن ساخته شده
    candle_ts: int = 0
    # حداکثر انحراف مجاز قیمت از لحظه‌ی سیگنال (درصد)
    max_drift_pct: float = 1.5


# ----------------------------------------------------------------------------
# تولید سیگنال روی آخرین کندل
# ----------------------------------------------------------------------------


def analyse(candles: Sequence[Candle], p: StrategyParams, symbol: str = "") -> Optional[SignalPlan]:
    """
    وضعیت لحظه‌ای را تحلیل می‌کند و یک SignalPlan برمی‌گرداند.
    action می‌تواند BUY (شرایط کامل)، EXIT (سیگنال خروج) یا WAIT باشد.
    """
    need = max(p.ema_slow, p.rsi_period, p.atr_period) + 5
    if len(candles) < need:
        return None

    closes = [c.close for c in candles]
    highs = [c.high for c in candles]
    lows = [c.low for c in candles]

    ef = ema(closes, p.ema_fast)
    es = ema(closes, p.ema_slow)
    rv = rsi(closes, p.rsi_period)
    av = atr(highs, lows, closes, p.atr_period)

    i = len(candles) - 1
    price = closes[i]
    a = av[i]
    if a is None or a <= 0:
        return None

    ef_now, es_now = ef[i], es[i]
    ef_prev, es_prev = ef[i - 1], es[i - 1]
    r = rv[i]

    atr_pct = a / price * 100.0
    trend = "صعودی" if (ef_now and es_now and ef_now > es_now) else "نزولی"

    blockers: List[str] = []
    if not (ef_now and es_now and ef_prev and es_prev):
        blockers.append("داده‌ی کافی برای محاسبه‌ی روند وجود ندارد")
    else:
        if not (ef_now > es_now):
            blockers.append(f"روند {trend} است؛ EMA{p.ema_fast} زیر EMA{p.ema_slow}")
        if r is None:
            blockers.append("RSI محاسبه نشد")
        elif r < p.rsi_min:
            blockers.append(f"RSI = {r:.1f} ضعیف است (زیر {p.rsi_min:.0f}) — مومنتوم کافی نیست")
        elif r > p.rsi_max:
            blockers.append(f"RSI = {r:.1f} اشباع خرید است (بالای {p.rsi_max:.0f}) — ورود دیر است")

    if atr_pct < p.min_atr_pct:
        blockers.append(
            f"نوسان روزانه {atr_pct:.2f}٪ است (کمتر از {p.min_atr_pct:.1f}٪) — "
            f"با کارمزد {p.fee_pct:.2f}٪ به‌سختی سود می‌دهد"
        )

    stop_dist = p.atr_stop_mult * a
    target_dist = p.atr_target_mult * a
    entry = price
    stop = price - stop_dist
    target = price + target_dist
    rr = target_dist / stop_dist if stop_dist > 0 else 0.0

    # آیا کندل آخر بالای EMA سریع بسته شده؟
    above = ef_now is not None and price > ef_now

    crossed_up = False
    if ef_now and es_now and ef_prev and es_prev:
        crossed_up = ef_prev <= es_prev and ef_now > es_now

    if not blockers and above:
        action = "BUY"
        if crossed_up:
            reason = (
                f"تقاطع تازه‌ی EMA{p.ema_fast} از EMA{p.ema_slow} (شروع روند)، "
                f"RSI = {r:.1f} در محدوده‌ی سالم، نوسان {atr_pct:.2f}٪"
            )
        else:
            reason = (
                f"روند صعودی برقرار است، قیمت بالای EMA{p.ema_fast} بسته شد، "
                f"RSI = {r:.1f}، نوسان {atr_pct:.2f}٪"
            )
    elif not blockers:
        action = "WAIT"
        reason = f"شرایط روند و مومنتوم خوب است، ولی قیمت زیر EMA{p.ema_fast} بسته شد"
        blockers.append(f"قیمت ({price:.6g}) زیر EMA{p.ema_fast} ({ef_now:.6g}) است")
    else:
        action = "WAIT"
        reason = "شرایط ورود کامل نیست"

    # امتیاز اطمینان: هرچه فیلترها بهتر، بالاتر (فقط برای نمایش، نه تضمین)
    conf = 0
    if ef_now and es_now and ef_now > es_now:
        conf += 40
    if r is not None:
        if 50 <= r <= 62:
            conf += 30
        elif 45 <= r < 50 or 62 < r <= 68:
            conf += 18
    if atr_pct >= p.min_atr_pct * 1.8:
        conf += 15
    elif atr_pct >= p.min_atr_pct:
        conf += 8
    if crossed_up:
        conf += 10
    if above:
        conf += 5

    return SignalPlan(
        symbol=symbol,
        action=action,
        reason=reason,
        price=price,
        entry=entry,
        stop=stop,
        target=target,
        atr=a,
        rr=rr,
        risk_pct=p.fee_pct,
        confidence=min(conf, 100),
        blockers=blockers,
        hold_days=p.max_hold_days,
        trend=trend,
        rsi_value=r,
        atr_pct=atr_pct,
        candle_ts=candles[i].ts,
    )


# ----------------------------------------------------------------------------
# اندازه‌گذاری پوزیشن بر اساس سرمایه
# ----------------------------------------------------------------------------


def size_position(plan: SignalPlan, capital: float, risk_per_trade_pct: float) -> SignalPlan:
    """
    حجم پوزیشن را طوری می‌سازد که اگر حد ضرر بخورد، فقط
    risk_per_trade_pct درصد از سرمایه از دست برود. (مستقل از نماد و قیمت)

    اگر سرمایه یا درصد ریسک نامعتبر باشد، حجم صفر می‌شود — هرگز حجم منفی.
    """
    stop_dist = abs(plan.entry - plan.stop)

    # اعتبارسنجی ورودی‌ها: بدون این، سرمایه‌ی منفی حجم منفی تولید می‌کرد
    if not (capital > 0) or not (risk_per_trade_pct > 0) or stop_dist <= 0 or plan.entry <= 0:
        plan.qty = 0.0
        plan.notional = 0.0
        plan.risk_amount = 0.0
        plan.fee_amount = 0.0
        return plan

    risk_amount = capital * risk_per_trade_pct / 100.0
    qty = risk_amount / stop_dist
    notional = qty * plan.entry

    # بدون اهرم: ارزش پوزیشن بیشتر از سرمایه نشود
    if notional > capital:
        qty = capital / plan.entry
        notional = qty * plan.entry
        risk_amount = qty * stop_dist

    plan.qty = max(0.0, qty)
    plan.notional = max(0.0, notional)
    plan.risk_amount = max(0.0, risk_amount)
    # کارمزد رفت‌وبرگشت روی ارزش پوزیشن
    plan.fee_amount = plan.notional * (plan.risk_pct / 100.0)
    return plan


def check_drift(plan: SignalPlan, current_price: Optional[float]) -> Optional[str]:
    """
    محافظ «قیمت کهنه».

    سیگنال روی قیمت بسته‌شدن کندل روزانه ساخته می‌شود. اگر شما چند ساعت بعد
    آن را ببینید، قیمت بازار ممکن است حرکت کرده باشد و ورود روی قیمت اعلام‌شده
    دیگر ممکن نباشد. اگر اختلاف از حد مجاز بگذرد، باید صریح هشدار بدهیم،
    وگرنه کاربر با حد ضرر جابه‌جاشده وارد می‌شود.

    خروجی: متن هشدار، یا None اگر همه‌چیز مرتب باشد.
    """
    if not current_price or current_price <= 0 or plan.entry <= 0:
        return None
    drift_pct = (current_price - plan.entry) / plan.entry * 100.0
    if abs(drift_pct) <= plan.max_drift_pct:
        return None
    direction = "بالاتر" if drift_pct > 0 else "پایین‌تر"
    return (
        f"قیمت بازار از لحظه‌ی سیگنال {abs(drift_pct):.2f}٪ {direction} رفته است. "
        f"ورود روی قیمت اعلام‌شده دیگر ممکن نیست. "
        f"پیشنهاد: این سیگنال را رها کنید و منتظر سیگنال بعدی بمانید."
    )


def drift_pct(plan: SignalPlan, current_price: Optional[float]) -> Optional[float]:
    if not current_price or current_price <= 0 or plan.entry <= 0:
        return None
    return (current_price - plan.entry) / plan.entry * 100.0


# ----------------------------------------------------------------------------
# شبیه‌سازی روی داده‌ی تاریخی — همان منطق، بدون بازنویسی
# ----------------------------------------------------------------------------


@dataclass
class SimTrade:
    entry_i: int
    exit_i: int
    entry: float
    exit: float
    qty: float
    pnl: float
    r: float
    reason: str
    # حد ضرر و حد سودی که همان لحظه‌ی ورود تعیین شده بودند.
    # نگه‌داشتنشان اجازه می‌دهد تأیید کنیم شبیه‌ساز دقیقاً همان فرمول
    # ATR ربات زنده را به کار می‌برد.
    stop: float = 0.0
    target: float = 0.0


def simulate(
    candles: Sequence[Candle],
    p: StrategyParams,
    capital: float = 10_000_000.0,
    risk_pct: float = 1.0,
    symbol: str = "",
    bars_per_day: int = 1,
):
    """
    شبیه‌ساز رویدادمحور با همان قواعد سیگنال.
    خروجی: (equity_curve, trades, stats)
    """
    n = len(candles)
    warm = max(p.ema_slow, p.rsi_period, p.atr_period) + 5
    if n < warm + 10:
        return [], [], {}

    closes = [c.close for c in candles]
    highs = [c.high for c in candles]
    lows = [c.low for c in candles]
    ef = ema(closes, p.ema_fast)
    es = ema(closes, p.ema_slow)
    rv = rsi(closes, p.rsi_period)
    av = atr(highs, lows, closes, p.atr_period)

    fee = p.fee_side()
    equity = capital
    curve = [(candles[warm].ts, capital)]
    trades: List[SimTrade] = []

    pos = False
    entry = stop = target = 0.0
    # حد ضرر/هدفی که در لحظه‌ی ورود تعیین شد؛ جدا نگه داشته می‌شود چون
    # `stop` ممکن است بعداً به سربه‌سر منتقل شود.
    recorded_stop = recorded_target = 0.0
    qty = 0.0
    entry_i = 0
    risk_amt = 0.0
    stopped_to_be = False

    start = warm
    # همان قواعد analyse، ولی با اندیکاتورهای پیش‌محاسبه‌شده تا الگوریتم O(n) بماند
    for i in range(start, n - 1):
        price = closes[i]
        a = av[i]
        if a is None or a <= 0:
            continue
        ef_now, es_now = ef[i], es[i]
        r = rv[i]

        # ---------------- مدیریت پوزیشن باز ----------------
        if pos:
            exit_price = None
            reason = ""
            if lows[i] <= stop:
                exit_price, reason = stop, "حد ضرر"
            elif highs[i] >= target:
                exit_price, reason = target, "حد سود"
            elif (i - entry_i) >= p.max_hold_days * bars_per_day:
                exit_price, reason = price, "خروج زمانی"

            # انتقال حد ضرر به سربه‌سر
            if not stopped_to_be and exit_price is None:
                gained_r = (highs[i] - entry) / (entry - stop) if entry > stop else 0.0
                if gained_r >= p.breakeven_at_r:
                    stop = entry * (1 + fee)
                    stopped_to_be = True

            if exit_price is not None:
                # کارمزد رفت‌وبرگشت (ورود + خروج) یک‌بار و همان لحظه‌ی بستن
                # از سود/زیان کسر می‌شود. هنگام باز کردن پوزیشن چیزی کسر
                # نمی‌کنیم، وگرنه کارمزد ورود دو بار حساب می‌شود.
                gross = (exit_price - entry) * qty
                cost = qty * (entry + exit_price) * fee
                pnl = gross - cost
                equity += pnl
                trades.append(
                    SimTrade(entry_i, i, entry, exit_price, qty, pnl,
                             pnl / risk_amt if risk_amt > 0 else 0.0, reason,
                             stop=recorded_stop, target=recorded_target)
                )
                pos = False
                stopped_to_be = False
                curve.append((candles[i].ts, equity))

        # ---------------- بررسی ورود (همان فیلترهای analyse) ----------------
        if not pos:
            if ef_now is None or es_now is None or r is None:
                continue
            atr_pct = a / price * 100.0
            ok = (
                ef_now > es_now
                and p.rsi_min <= r <= p.rsi_max
                and atr_pct >= p.min_atr_pct
                and price > ef_now
            )
            if not ok:
                continue

            entry = candles[i + 1].open  # ورود در بازشدن کندل بعد
            stop = entry - p.atr_stop_mult * a
            target = entry + p.atr_target_mult * a
            recorded_stop, recorded_target = stop, target
            stop_dist = entry - stop
            if stop_dist <= 0:
                continue
            risk_amt = equity * risk_pct / 100.0
            qty = min(risk_amt / stop_dist, equity / entry)
            risk_amt = qty * stop_dist
            pos = True
            entry_i = i + 1
            stopped_to_be = False
            # توجه: کارمزد ورود اینجا کسر نمی‌شود؛ در لحظه‌ی بستن، همراه با
            # کارمزد خروج یک‌جا حساب می‌شود (نگاه کنید به بلوک خروج).

    # بستن پوزیشن باز در پایان
    if pos:
        price = closes[-1]
        pnl = (price - entry) * qty - qty * (entry + price) * fee
        equity += pnl
        trades.append(SimTrade(entry_i, n - 1, entry, price, qty, pnl,
                               pnl / risk_amt if risk_amt > 0 else 0.0, "پایان داده",
                               stop=recorded_stop, target=recorded_target))
        curve.append((candles[-1].ts, equity))

    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    gw = sum(t.pnl for t in wins)
    gl = -sum(t.pnl for t in losses)
    peak, mdd = capital, 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = min(mdd, (v - peak) / peak if peak else 0.0)

    stats = {
        "final_equity": equity,
        "return_pct": (equity / capital - 1) * 100,
        "n_trades": len(trades),
        "win_rate": len(wins) / len(trades) * 100 if trades else 0.0,
        "avg_win_r": sum(t.r for t in wins) / len(wins) if wins else 0.0,
        "avg_loss_r": sum(t.r for t in losses) / len(losses) if losses else 0.0,
        "expectancy_r": sum(t.r for t in trades) / len(trades) if trades else 0.0,
        "profit_factor": gw / gl if gl > 0 else (math.inf if gw > 0 else 0.0),
        "max_dd_pct": mdd * 100,
        "buy_hold_pct": (closes[-1] / closes[start] - 1) * 100,
        "total_fees": sum(t.qty * (t.entry + t.exit) * fee for t in trades),
        "avg_hold_days": (
            sum(t.exit_i - t.entry_i for t in trades) / len(trades) / bars_per_day
            if trades else 0.0
        ),
    }
    return curve, trades, stats
