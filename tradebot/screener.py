# -*- coding: utf-8 -*-
"""
موتور اسکن کل بازار.

مسئله:
    کاربر می‌خواهد کل بازار (۱۸۷ جفت‌ارز تومانی) تحلیل شود، نه فقط ۳ نماد.
    ولی دریافت کندل هر نماد ~۱.۵ ثانیه طول می‌کشد. ۱۵۰ نماد = ۲۲۹ ثانیه
    که برای یک اسکن روزانه غیرقابل قبول است.

راه‌حل (سه مرحله‌ای):
    ۱. **فیلتر رایگان:** فهرست بازارها (یک درخواست، ۴ ثانیه) آمار ۲۴ ساعته
       همه‌ی ۳۷۳ نماد را می‌دهد. با آن، نمادهای بی‌حجم و استیبل‌کوین و
       اهرمی حذف می‌شوند. این مرحله هیچ هزینه‌ی کندلی ندارد.
    ۲. **دریافت موازی کندل:** برای نمادهای باقی‌مانده، کندل‌ها با چند
       رشته به‌طور همزمان گرفته می‌شوند. سرعت چند برابر می‌شود.
    ۳. **رتبه‌بندی:** سیگنال‌ها با امتیاز ترکیبی (کیفیت سیگنال + حجم +
       نوسان) مرتب می‌شوند و بهترین‌ها برگردانده می‌شوند.

توجه مهم درباره‌ی «بهترین»:
    «بهترین» در اینجا یعنی «بهترین شرایط فعلی الگو»، نه «سودده‌ترین
    نماد گذشته». انتخاب نماد بر اساس سود گذشته = overfitting و همان
    دامی است که پول مردم را می‌خورد. این ماژول عمداً از سود گذشته
    استفاده نمی‌کند.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

STABLES = {"USDT", "USDC", "BUSD", "DAI", "TUSD", "USDD", "FDUSD", "PYUSD",
           "USDE", "USTC", "USDS", "USDP", "GUSD", "USDL"}
LEVERAGED = ("3L", "3S", "5L", "5S", "2L", "2S", "BULL", "BEAR", "UP", "DOWN")


@dataclass
class Candidate:
    """یک فرصت کاندید در بازار."""
    pair: str
    base: str = ""
    quote: str = ""
    price: float = 0.0
    volume_24h: float = 0.0       # حجم تومانی ۲۴ ساعته
    change_24h: Optional[float] = None
    plan: object = None           # SignalPlan
    score: float = 0.0
    reject_reason: str = ""
    fetched: bool = False

    def to_row(self) -> dict:
        return {
            "pair": self.pair, "base": self.base, "price": self.price,
            "volume_24h": self.volume_24h, "change_24h": self.change_24h,
            "score": self.score, "fetched": self.fetched,
            "reject_reason": self.reject_reason,
        }


# ----------------------------------------------------------------------------
# مرحله ۱: فیلتر رایگان از فهرست بازارها
# ----------------------------------------------------------------------------


def list_tradable(exchange, min_volume: float = 0.0,
                  quote_suffix: str = "TMN") -> List[Candidate]:
    """
    نمادهای قابل معامله را از فهرست بازارها بیرون می‌کشد.

    این تابع **هیچ درخواست کندلی** نمی‌فرستد — فقط از داده‌ی فهرست
    استفاده می‌کند که یک درخواست است.
    """
    out: List[Candidate] = []
    try:
        markets = exchange.markets()
    except Exception:  # noqa: BLE001
        return []
    if not markets:
        return []

    for sym, info in markets.items():
        if not sym.endswith(quote_suffix):
            continue
        base = (info.get("baseAsset") or "").upper()
        if not base or len(base) > 12:
            continue
        if base in STABLES:
            continue
        if any(base.endswith(x) or x in base for x in LEVERAGED):
            continue
        stats = info.get("stats") or {}
        try:
            qv = float(stats.get("24h_quoteVolume") or 0)
        except (TypeError, ValueError):
            qv = 0.0
        if qv < min_volume:
            continue
        try:
            price = float(stats.get("lastPrice") or 0)
        except (TypeError, ValueError):
            price = 0.0
        try:
            ch = float(stats.get("24h_ch")) if stats.get("24h_ch") is not None else None
        except (TypeError, ValueError):
            ch = None
        out.append(Candidate(pair=sym, base=base, quote=quote_suffix,
                             price=price, volume_24h=qv, change_24h=ch))

    out.sort(key=lambda c: c.volume_24h, reverse=True)
    return out


# ----------------------------------------------------------------------------
# کش کندل — تا اسکن تکراری، درخواست تکراری نفرستد
# ----------------------------------------------------------------------------


class CandleCache:
    """کندل‌ها را برای مدت کوتاه نگه می‌دارد تا اسکن تکراری سریع شود."""

    def __init__(self, ttl: float = 1200.0):
        self.ttl = max(30.0, ttl)
        self._data: Dict[str, Tuple[float, object]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str):
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if item and (now - item[0]) < self.ttl:
                self.hits += 1
                return item[1]
            self.misses += 1
        return None

    def put(self, key: str, value) -> None:
        with self._lock:
            self._data[key] = (time.time(), value)

    def stats(self) -> dict:
        with self._lock:
            return {"hits": self.hits, "misses": self.misses,
                    "size": len(self._data)}


# ----------------------------------------------------------------------------
# مرحله ۲ و ۳: دریافت موازی و رتبه‌بندی
# ----------------------------------------------------------------------------


def fetch_parallel(pairs: List[str], fetch_fn: Callable[[str], object],
                   workers: int = 8, budget_seconds: float = 240.0,
                   progress: Optional[Callable[[int, int], None]] = None
                   ) -> Dict[str, object]:
    """
    کندل‌ها را به‌طور موازی می‌گیرد.

    workers: تعداد درخواست همزمان. بیش از حد بالا، صرافی ممکن است
    محدود کند؛ ۸ یک تعادل محافظه‌کارانه است.

    budget_seconds: اگر از این بیشتر شد، بقیه رها می‌شوند تا ربات
    قفل نشود. نمادهای رهاشده در نتیجه می‌آیند (به‌عنوان ناتمام).
    """
    results: Dict[str, object] = {}
    if not pairs:
        return results

    done = 0
    total = len(pairs)
    start = time.time()

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(pairs)))) as pool:
        futures = {pool.submit(fetch_fn, p): p for p in pairs}
        for fut in as_completed(futures):
            pair = futures[fut]
            done += 1
            if progress:
                try:
                    progress(done, total)
                except Exception:  # noqa: BLE001
                    pass
            try:
                results[pair] = fut.result(timeout=30)
            except Exception:  # noqa: BLE001
                results[pair] = None
            if (time.time() - start) > budget_seconds:
                # بودجه تمام شد؛ بقیه را لغو می‌کنیم
                for f2 in futures:
                    f2.cancel()
                break
    return results


def score_plan(plan, candidate: Candidate, max_volume: float,
               ideal_atr_pct: float = 4.0) -> float:
    """
    امتیاز ترکیبی یک فرصت.

    عمداً از «سود گذشته» استفاده نمی‌کند — چون آن overfitting است.
    به‌جایش سه چیز را می‌سنجد:
      • کیفیت الگوی فعلی (اطمینان)
      • نقدشوندگی (حجم) — نماد بی‌حجم، سفارش شما را بد پر می‌کند
      • نوسان مناسب — نه بی‌جان، نه دیوانه

    خروجی: عددی بین ۰ تا ۱۰۰.
    """
    if plan is None:
        return 0.0

    # ۱. کیفیت الگو: ۰ تا ۵۰
    conf = getattr(plan, "confidence", 0) or 0
    score = min(50.0, conf * 0.5)

    # ۲. نقدشوندگی: ۰ تا ۳۰ (نسبت به بزرگ‌ترین حجم بازار)
    if max_volume > 0:
        ratio = min(1.0, candidate.volume_24h / max_volume)
        score += 30.0 * (ratio ** 0.4)

    # ۳. نوسان مناسب: ۰ تا ۲۰
    atr_pct = getattr(plan, "atr_pct", 0.0) or 0.0
    if atr_pct > 0:
        # نزدیک بودن به نوسان ایده‌آل، امتیاز کامل می‌گیرد
        dist = abs(atr_pct - ideal_atr_pct) / ideal_atr_pct
        score += 20.0 * max(0.0, 1.0 - dist)

    # ۴. جریمه‌ی نسبت سود به زیان پایین
    rr = getattr(plan, "rr", 0.0) or 0.0
    if rr < 1.5:
        score *= 0.75
    elif rr >= 2.0:
        score *= 1.05

    return round(min(100.0, score), 2)


def rank_candidates(candidates: List[Candidate]) -> List[Candidate]:
    """ابتدا آماده‌های ورود، بعد بقیه؛ هر کدام با امتیاز نزولی."""
    ready = [c for c in candidates if c.plan is not None
             and getattr(c.plan, "action", "") == "BUY"]
    ready.sort(key=lambda c: c.score, reverse=True)
    return ready


def watchlist(candidates: List[Candidate], limit: int = 3) -> List[Candidate]:
    """
    نزدیک‌ترین‌ها به شرایط ورود.

    برای وقتی که هیچ نمادی آماده نیست، این‌ها را نشان می‌دهیم تا کاربر
    بداند بازار کجاست.
    """
    near = [c for c in candidates if c.plan is not None
            and getattr(c.plan, "action", "") != "BUY"]
    # کسانی که فقط یک شرط کم دارند، اول می‌آیند
    near.sort(key=lambda c: (len(getattr(c.plan, "blockers", []) or []),
                             -c.score))
    return near[:limit]
