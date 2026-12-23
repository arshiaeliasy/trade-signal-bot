# -*- coding: utf-8 -*-
"""
لایه‌ی قیمت — تضمین تازگی قیمت‌ها.

مسئله‌ای که حل می‌کند:
    قیمت روی صفحه‌ی شما باید تازه باشد. اگر ربات قیمتی را نشان بدهد که
    نیم ساعت پیش گرفته شده، شما بر اساس عدد غلط تصمیم می‌گیرید.

روش:
    ۱. قیمت از دفتر سفارش گرفته می‌شود (تازه‌ترین منبع در API والکس).
    ۲. کش فقط برای مدت کوتاه (پیش‌فرض ۱۵ ثانیه) نگه داشته می‌شود.
    ۳. هر قیمت با «سن» خودش برچسب می‌خورد. اگر قدیمی باشد، هشدار داده می‌شود.

چرا کش کوتاه لازم است؟
    والکس حدود ۱.۳ ثانیه برای هر درخواست زمان می‌برد. اگر هر ثانیه
    درخواست بفرستیم، ممکن است محدود شویم. کش ۱۵ ثانیه‌ای تعادل است:
    قیمت عملاً تازه، ولی فشار روی API کم.

نکته‌ی مهم: این «قیمت لحظه‌ای» است، ولی «لحظه‌ای مطلق» نیست.
    تأخیر واقعی اندازه‌گیری‌شده حدود ۱ تا ۲ ثانیه است. برای استراتژی
    روزانه این کاملاً کافی است. برای اسکالپ ثانیه‌ای، باید از
    WebSocket صرافی استفاده کرد که خارج از محدوده‌ی این ابزار است.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple


@dataclass
class PriceQuote:
    """یک قیمت با زمان و منبعش."""
    symbol: str
    price: float
    ts: float                  # زمان خواندن (ثانیه‌ی یونیکس)
    source: str = "orderbook"

    def age_at(self, now: float) -> float:
        """
        سن نسبت به یک زمان مشخص.

        توجه: عمداً هیچ پراپرتی `age_sec` وجود ندارد که خودش ساعت
        واقعی را بخواند — چون در تست‌ها ساعت تزریقی با ساعت واقعی
        فرق دارد و نتیجه‌ی غلط می‌دهد. سن را همیشه از PriceFeed
        بگیرید که ساعتش را می‌داند.
        """
        return max(0.0, now - self.ts)


def age_text(a: float) -> str:
    if a < 5:
        return "همین حالا"
    if a < 60:
        return f"{a:.0f} ثانیه پیش"
    if a < 3600:
        return f"{a/60:.0f} دقیقه پیش"
    return f"{a/3600:.1f} ساعت پیش"


class PriceFeed:
    """
    قیمت‌ها را با کش کوتاه‌مدت نگه می‌دارد و تازگی‌شان را گزارش می‌دهد.

    استفاده:
        feed = PriceFeed(ttl=15)
        q = feed.get("BTCTMN", fetch_fn)
        print(q.price, q.age_text())

    نکته: `clock` قابل تزریق است تا تست‌ها به زمان واقعی وابسته نباشند.
    """

    def __init__(self, ttl: float = 15.0, stale_after: float = 120.0,
                 clock=None):
        # ttl: چند ثانیه یک قیمت معتبر است (بعد از آن دوباره خوانده می‌شود)
        self.ttl = max(1.0, float(ttl))
        # stale_after: از این سن به بعد، قیمت «کهنه» اعلام می‌شود
        self.stale_after = max(self.ttl, float(stale_after))
        self._clock = clock or time.time
        self._cache: Dict[str, PriceQuote] = {}
        self._lock = threading.Lock()
        self.reads = 0
        self.network_reads = 0
        self.failures = 0

    def now(self) -> float:
        return float(self._clock())

    # ------------------------------------------------------------------ خواندن
    def get(self, symbol: str, fetch: Callable[[str], Optional[float]],
            force: bool = False) -> Optional[PriceQuote]:
        """
        قیمت را می‌دهد. اگر کش تازه باشد، از کش؛ وگرنه از شبکه.

        در صورت خطای شبکه، آخرین قیمت موجود برگردانده می‌شود (با سن
        واقعی‌اش) تا ربات کرش نکند — ولی سن نشان می‌دهد که کهنه است.
        """
        symbol = (symbol or "").upper()
        if not symbol:
            return None
        now = self.now()

        with self._lock:
            self.reads += 1
            cached = self._cache.get(symbol)
            if cached and not force and (now - cached.ts) < self.ttl:
                return cached

        # خواندن از شبکه (بیرون از قفل تا درخواست‌های موازی همدیگر را قفل نکنند)
        price: Optional[float] = None
        try:
            price = fetch(symbol)
        except Exception:
            price = None

        with self._lock:
            if price and price > 0:
                self.network_reads += 1
                q = PriceQuote(symbol, float(price), self.now(), "orderbook")
                self._cache[symbol] = q
                return q
            self.failures += 1
            # خطا: آخرین قیمت را با سن واقعی برگردان
            return self._cache.get(symbol)

    def get_many(self, symbols, fetch: Callable[[str], Optional[float]],
                 force: bool = False) -> Dict[str, Optional[PriceQuote]]:
        out: Dict[str, Optional[PriceQuote]] = {}
        for s in symbols:
            out[s] = self.get(s, fetch, force=force)
        return out

    # ------------------------------------------------------------------ وضعیت
    def age(self, symbol: str) -> Optional[float]:
        """سن قیمت یک نماد بر حسب ثانیه، یا None اگر قیمتی نداریم."""
        return self.age_of(self._cache.get((symbol or "").upper()))

    def age_of(self, quote: Optional[PriceQuote]) -> Optional[float]:
        return quote.age_at(self.now()) if quote else None

    def age_text(self, symbol: str) -> str:
        a = self.age(symbol)
        return age_text(a) if a is not None else "نامعلوم"

    def is_stale(self, symbol: str) -> bool:
        a = self.age(symbol)
        return a is None or a > self.stale_after

    def stats(self) -> dict:
        with self._lock:
            return {
                "reads": self.reads,
                "network_reads": self.network_reads,
                "cache_hits": self.reads - self.network_reads - self.failures,
                "failures": self.failures,
                "cached_symbols": len(self._cache),
            }

    def invalidate(self, symbol: Optional[str] = None) -> None:
        with self._lock:
            if symbol:
                self._cache.pop(symbol.upper(), None)
            else:
                self._cache.clear()


# ----------------------------------------------------------------------------
# متن سن قیمت برای پیام‌ها
# ----------------------------------------------------------------------------


def freshness_line(pairs_and_quotes, stale_after: float = 120.0,
                   now: Optional[float] = None) -> str:
    """
    یک خط خلاصه از تازگی قیمت‌ها می‌سازد.
    خروجی نمونه: «قیمت‌ها: ۸ ثانیه پیش ✅»
    """
    now = time.time() if now is None else now
    ages = [q.age_at(now) for q in pairs_and_quotes if q is not None]
    if not ages:
        return "⚠️ قیمت‌ها خوانده نشد"
    worst = max(ages)
    if worst < 60:
        txt = f"{worst:.0f} ثانیه پیش"
    elif worst < 3600:
        txt = f"{worst/60:.0f} دقیقه پیش"
    else:
        txt = f"{worst/3600:.1f} ساعت پیش"
    mark = "✅" if worst <= stale_after else "⚠️ کهنه"
    return f"تازگی قیمت‌ها: {txt} {mark}"
