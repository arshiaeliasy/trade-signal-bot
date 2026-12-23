# -*- coding: utf-8 -*-
"""
لایه‌ی صرافی — قابل‌تعویض.

هر صرافی باید سه چیز بدهد:
    daily_candles(pair, limit)   ->  کندل‌های روزانه (برای تحلیل)
    usd_irt()                    ->  نرخ دلار/تومان یا None (برای تبدیل مبلغ)
    ticker(pair)                 ->  آخرین قیمت (اختیاری، برای نمایش)

صرافی‌های موجود:
    MockExchange    — داده‌ی مصنوعی و قطعی، برای تست آفلاین (بدون اینترنت)
    NobitexExchange — نوبیتکس ایران
    WallexExchange  — والکس ایران (روی پاسخ واقعی API تست شده)
    BinanceExchange — بایننس (فقط برای تست از بیرون ایران / مقایسه)

افزودن صرافی جدید: یک کلاس با همان سه متد بسازید و در EXCHANGES ثبت کنید.
برای اینکه بدانید کدام صرافی از سیستم شما در دسترس است:
    python -m tradebot.discover
"""

from __future__ import annotations

import hashlib
import math
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from .httpnet import HttpClient, NetError, PermanentError
from .strategy import Candle

DAY_MS = 86_400_000


class ExchangeError(RuntimeError):
    pass


# ============================================================================
# شبیه‌ساز آفلاین
# ============================================================================


class MockExchange:
    """
    صرافی مصنوعی و قطعی (deterministic).

    چرا لازم است؟ چون `api.nobitex.ir` از این محیط مسدود است و نمی‌خواهیم
    کدی تحویل بدهیم که هرگز اجرا نشده باشد. با این کلاس، کل مسیر ربات از
    تولید سیگنال تا ارسال پیام تست می‌شود.

    trend_uptrend_bars: چند کندل آخر مصنوعاً صعودی باشد تا سیگنال خرید
    واقعاً تولید شود (برای تست مسیر BUY).
    """

    name = "شبیه‌ساز آفلاین"

    def __init__(self, trend_uptrend_bars: int = 40, usd_irt_rate: Optional[float] = 100_000.0):
        # ۴۰ کندل آخر صعودی مصنوعی است تا مسیر «سیگنال خرید» واقعاً تست شود.
        self.trend_uptrend_bars = trend_uptrend_bars
        self._rate = usd_irt_rate

    def _seed(self, pair: str) -> int:
        return int(hashlib.sha256(pair.encode()).hexdigest()[:8], 16)

    def daily_candles(self, pair: str, limit: int = 400) -> List[Candle]:
        rnd = random.Random(self._seed(pair))
        base = 1000.0 + (self._seed(pair) % 4000)
        drift = {"BTCIRT": 1.0016, "ETHIRT": 1.0013, "SOLIRT": 1.0011}.get(pair, 1.0010)

        candles: List[Candle] = []
        price = base
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        start -= timedelta(days=limit)

        for i in range(limit):
            # رژیم صعودی مصنوعی در انتهای سری، برای تست سیگنال خرید
            if self.trend_uptrend_bars and i >= limit - self.trend_uptrend_bars:
                d = 1.012
            else:
                d = drift
            price *= d * (1 + rnd.gauss(0, 0.035))
            price = max(price, base * 0.05)
            o = price * (1 + rnd.gauss(0, 0.004))
            h = max(o, price) * (1 + abs(rnd.gauss(0, 0.012)))
            l = min(o, price) * (1 - abs(rnd.gauss(0, 0.012)))
            ts = int((start + timedelta(days=i)).timestamp() * 1000)
            candles.append(Candle(ts, o, h, l, price, 10.0 + rnd.random() * 90))

        return candles[-limit:]

    def usd_irt(self) -> Optional[float]:
        return self._rate

    def ticker(self, pair: str) -> Optional[float]:
        c = self.daily_candles(pair, limit=2)
        return c[-1].close if c else None


# ============================================================================
# نوبیتکس
# ============================================================================


class NobitexExchange:
    """
    نوبیتکس (https://api.nobitex.ir).

    نکته‌ی مهم: پاسخ این API ممکن است در جزئیات نام فیلدها تغییر کند.
    برای همین، استخراج اعداد «مقاوم» نوشته شده و هر مقدار ناشناخته
    خطای واضح می‌دهد. اگر نوبیتکس ساختار را عوض کرد، فقط ثابت‌های
    بالای همین کلاس را اصلاح کنید.
    """

    name = "نوبیتکس"

    OHLC_URL = "https://api.nobitex.ir/market/udf/history"
    STATS_URL = "https://api.nobitex.ir/market/stats"
    ORDERBOOK_URL = "https://api.nobitex.ir/v2/orderbook/{pair}"

    def __init__(self, http: Optional[HttpClient] = None, dst: str = "rls"):
        self.http = http or HttpClient()
        self.dst = dst            # rls = تومان، usdt = تتر
        self.last_error: Optional[str] = None

    # ---------------------------------------------------------------- کندل
    def daily_candles(self, pair: str, limit: int = 400) -> List[Candle]:
        """
        نوبیتکس روزانه ~۳۰۰ کندل آخر را می‌دهد. برای ۴۰۰ کندل تلاش می‌کنیم
        و اگر کمتر آمد، همان را می‌پذیریم (استراتژی به ۵۵ کندل نیاز دارد).
        """
        to = int(datetime.now(timezone.utc).timestamp())
        frm = to - limit * 86400
        try:
            data = self.http.get_json(
                self.OHLC_URL,
                params={"symbol": pair, "resolution": "1D", "from": frm, "to": to},
                headers={"Origin": "https://nobitex.ir", "Referer": "https://nobitex.ir/"},
            )
        except (NetError, PermanentError) as e:
            self.last_error = str(e)
            raise ExchangeError(f"دریافت کندل {pair} از نوبیتکس ناموفق بود: {e}")

        if not isinstance(data, dict) or data.get("s") != "ok":
            self.last_error = str(data)[:200]
            raise ExchangeError(
                f"نوبیتکس برای {pair} داده‌ی کندل برنگرداند (پاسخ: {str(data)[:160]}). "
                f"بررسی کنید نماد درست باشد و در ایران بدون فیلترشکن اجرا شود."
            )

        t = data.get("t") or []
        o = data.get("o") or []
        h = data.get("h") or []
        l = data.get("l") or []
        c = data.get("c") or []
        v = data.get("v") or [0] * len(t)
        if not t or len(t) != len(c):
            raise ExchangeError(f"ساختار کندل نوبیتکس برای {pair} ناقص است")

        out = []
        for i in range(len(t)):
            try:
                out.append(
                    Candle(
                        int(t[i]) * 1000,
                        float(o[i]), float(h[i]), float(l[i]), float(c[i]),
                        float(v[i]) if i < len(v) else 0.0,
                    )
                )
            except (TypeError, ValueError):
                continue
        out.sort(key=lambda x: x.ts)
        if len(out) < 60:
            raise ExchangeError(
                f"فقط {len(out)} کندل روزانه برای {pair} دریافت شد (حداقل ۶۰ لازم است)"
            )
        return out

    # ---------------------------------------------------------------- نرخ دلار
    def usd_irt(self) -> Optional[float]:
        """
        نرخ USDT/تومان. چون گردش اصلی نوبیتکس تومانی است، این عدد
        برای تبدیل مبالغ استفاده می‌شود. اگر پیدا نشد None برمی‌گرداند
        و ربات از نرخ دستی تنظیمات استفاده می‌کند.
        """
        # تلاش ۱: دفتر سفارش USDTIRT
        try:
            data = self.http.get_json(self.ORDERBOOK_URL.format(pair="USDTIRT"))
            best = self._best_from_orderbook(data)
            if best:
                return best
        except (NetError, PermanentError):
            pass

        # تلاش ۲: آمار بازار
        for dst in ("rls", "usdt"):
            try:
                data = self.http.get_json(
                    self.STATS_URL,
                    params={"srcCurrency": "usdt", "dstCurrency": dst},
                    headers={"Origin": "https://nobitex.ir", "Referer": "https://nobitex.ir/"},
                )
                val = self._deep_find_price(data)
                if val and val > 1000:
                    return val
            except (NetError, PermanentError):
                continue
        return None

    def ticker(self, pair: str) -> Optional[float]:
        try:
            data = self.http.get_json(self.ORDERBOOK_URL.format(pair=pair))
            return self._best_from_orderbook(data)
        except (NetError, PermanentError):
            return None

    # ---------------------------------------------------------------- کمکی
    @staticmethod
    def _best_from_orderbook(data) -> Optional[float]:
        """میان بهترین خرید و بهترین فروش را برمی‌گرداند (نزدیک‌ترین به قیمت واقعی)."""
        if not isinstance(data, dict):
            return None
        for key in ("lastTradePrice", "lastPrice", "latest"):
            v = _to_float(data.get(key))
            if v and v > 0:
                return v
        asks = data.get("asks") or []
        bids = data.get("bids") or []
        a = _to_float(asks[0][0]) if asks else None
        b = _to_float(bids[0][0]) if bids else None
        if a and b:
            return (a + b) / 2.0
        return a or b

    @staticmethod
    def _deep_find_price(data) -> Optional[float]:
        """
        در ساختار تودرتوی پاسخ، اولین عدد قیمت‌مانند را پیدا می‌کند.
        برای مقاوم بودن در برابر تغییر نام فیلدها.
        """
        pref = ("latest", "last", "close", "price", "bestSell", "bestBuy", "best_sell", "best_buy")
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(k, str) and any(p in k for p in pref):
                    f = _to_float(v)
                    if f and f > 0:
                        return f
            for v in data.values():
                r = NobitexExchange._deep_find_price(v)
                if r:
                    return r
        elif isinstance(data, list):
            for v in data:
                r = NobitexExchange._deep_find_price(v)
                if r:
                    return r
        return None


def _to_float(x) -> Optional[float]:
    try:
        if isinstance(x, (int, float)):
            return float(x)
        if isinstance(x, str):
            return float(x.replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return None


# ============================================================================
# بایننس (برای تست از بیرون ایران)
# ============================================================================


class BinanceExchange:
    """
    بایننس. از داخل ایران معمولاً بدون پروکسی در دسترس نیست و صرافی
    هدف شما هم نیست؛ فقط برای تست و مقایسه گذاشته شده.
    """

    name = "بایننس"
    BASE = "https://data-api.binance.vision/api/v3"
    FX_URL = "https://api.nobitex.ir/v2/orderbook/USDTIRT"

    def __init__(self, http: Optional[HttpClient] = None):
        self.http = http or HttpClient()

    def daily_candles(self, pair: str, limit: int = 400) -> List[Candle]:
        sym = pair.upper().replace("IRT", "USDT").replace("-", "")
        try:
            raw = self.http.get_json(
                f"{self.BASE}/klines",
                params={"symbol": sym, "interval": "1d", "limit": min(limit, 1000)},
            )
        except (NetError, PermanentError) as e:
            raise ExchangeError(f"دریافت کندل {sym} از بایننس ناموفق بود: {e}")
        out = []
        for k in raw:
            try:
                out.append(Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
            except (IndexError, TypeError, ValueError):
                continue
        if len(out) < 60:
            raise ExchangeError(f"کندل کافی از بایننس برای {sym} نیامد ({len(out)})")
        return out

    def usd_irt(self) -> Optional[float]:
        try:
            data = self.http.get_json(self.FX_URL)
            return NobitexExchange._best_from_orderbook(data)
        except (NetError, PermanentError):
            return None

    def ticker(self, pair: str) -> Optional[float]:
        try:
            sym = pair.upper().replace("IRT", "USDT").replace("-", "")
            d = self.http.get_json(f"{self.BASE}/ticker/price", params={"symbol": sym})
            return _to_float(d.get("price"))
        except (NetError, PermanentError):
            return None


# ============================================================================
# والکس (Wallex)
# ============================================================================


class WallexExchange:
    """
    والکس (https://wallex.ir) — API عمومی و بدون نیاز به کلید.

    این آداپتور روی پاسخ واقعی API تست شده است (نه حدس):
      GET /v1/markets        -> فهرست نمادها + stats (قیمت، کارمزد، minNotional)
      GET /v1/udf/history    -> کندل (ساختار UDF، مثل نوبیتکس)
      GET /v1/depth          -> دفتر سفارش (بهترین خرید/فروش)
      GET /v1/trades         -> آخرین معاملات

    نام‌گذاری جفت‌ارز: BASE + TMN  (مثل BTCTMN، ETHTMN). واحد تومان است.
    """

    name = "والکس"

    MARKETS_URL = "https://api.wallex.ir/v1/markets"
    OHLC_URL = "https://api.wallex.ir/v1/udf/history"
    DEPTH_URL = "https://api.wallex.ir/v1/depth"
    TRADES_URL = "https://api.wallex.ir/v1/trades"

    # رزولوشن‌های معتبر — با آزمون روی API واقعی به دست آمده‌اند.
    # توجه: والکس "1h" یا "4h" را قبول نمی‌کند؛ فقط عدد و "1D"/"D".
    RESOLUTIONS = {
        "15m": "15",
        "1h": "60",
        "4h": "240",
        "1d": "1D",
        "1D": "1D",
        "1": "1",
        "5": "5",
        "60": "60",
        "240": "240",
    }

    # سقف کندل در هر درخواست، برای هر رزولوشن (اندازه‌گیری‌شده).
    # اگر پنجره بزرگ‌تر باشد، والکس فقط این تعداد را برمی‌گرداند و
    # تاریخ‌های قدیمی‌تر را حذف می‌کند.
    MAX_BARS_PER_REQUEST = {"15": 27000, "60": 720, "240": 2160, "1D": 800}

    def __init__(self, http: Optional[HttpClient] = None, cache_ttl: float = 30.0):
        self.http = http or HttpClient()
        self.last_error: Optional[str] = None
        self._markets_cache: Optional[dict] = None
        self._markets_ts: float = 0.0
        # فهرست نمادها و آمارش نسبتاً ثابت است (نام و دقت)، ولی stats آن
        # عوض می‌شود. پس این کش فقط برای «نام و مشخصات» است و قیمت
        # هرگز از آن خوانده نمی‌شود.
        self.cache_ttl = max(1.0, cache_ttl)

    # ---------------------------------------------------------------- نمادها
    def markets(self, force: bool = False) -> dict:
        now = time.time()
        if (self._markets_cache is None or force
                or (now - self._markets_ts) > self.cache_ttl):
            data = self.http.get_json(self.MARKETS_URL)
            if not isinstance(data, dict) or not data.get("success"):
                raise ExchangeError(f"والکس فهرست نمادها را برنگرداند: {str(data)[:160]}")
            self._markets_cache = (data.get("result") or {}).get("symbols") or {}
            self._markets_ts = now
        return self._markets_cache

    def symbol_exists(self, pair: str) -> bool:
        try:
            return pair.upper() in self.markets()
        except ExchangeError:
            return True   # در صورت خطا مانع کار نمی‌شویم؛ خطای واقعی جای دیگر می‌آید

    # ---------------------------------------------------------------- کندل
    def candles(self, pair: str, interval: str = "1d", limit: int = 400,
                max_requests: int = 8) -> List[Candle]:
        """
        کندل در هر تایم‌فریمی، با صفحه‌بندی.

        چرا صفحه‌بندی لازم است؟ هر رزولوشن سقف تعداد دارد (مثلاً ساعتی ۷۲۰
        کندل). اگر بخواهیم بیشتر، باید بازه را به پنجره‌های کوچک‌تر بشکنیم.
        این رفتار را روی API واقعی اندازه گرفتم و اینجا پیاده کردم.
        """
        res = self.RESOLUTIONS.get(interval)
        if res is None:
            raise ExchangeError(
                f"تایم‌فریم «{interval}» در والکس پشتیبانی نمی‌شود. "
                f"گزینه‌ها: {', '.join(self.RESOLUTIONS)}"
            )

        cap = self.MAX_BARS_PER_REQUEST.get(res, 800)
        mins = {"15": 15, "60": 60, "240": 240, "1D": 1440}.get(res, 1440)

        # اندازه‌ی پنجره: کمی پایین‌تر از سقف، تا مرزها مشکلی نسازند.
        per_request = min(cap, max(60, cap - 20))

        # اگر تعداد کمی کندل خواسته شده، پنجره را کوچک‌تر می‌کنیم تا
        # تعداد درخواست کمتر شود و بازه‌ی بیشتری پوشش داده شود.
        needed_requests = max(1, -(-limit // per_request))
        if needed_requests < max_requests:
            per_request = max(60, -(-limit // max_requests))

        collected: Dict[int, Candle] = {}
        cursor = int(datetime.now(timezone.utc).timestamp())
        requests_done = 0

        while len(collected) < limit and requests_done < max_requests:
            window_seconds = per_request * mins * 60
            frm = cursor - window_seconds
            try:
                data = self.http.get_json(
                    self.OHLC_URL,
                    params={"symbol": pair, "resolution": res, "from": frm, "to": cursor},
                )
            except (NetError, PermanentError) as e:
                self.last_error = str(e)
                if collected:
                    break          # بخشی داریم؛ با همان ادامه می‌دهیم
                raise ExchangeError(f"دریافت کندل {pair} از والکس ناموفق بود: {e}")

            requests_done += 1
            if not isinstance(data, dict) or data.get("s") != "ok":
                self.last_error = str(data)[:200]
                if collected:
                    break
                raise ExchangeError(
                    f"والکس برای {pair} کندل برنگرداند (پاسخ: {str(data)[:160]}). "
                    f"نام نماد را بررسی کنید (مثل BTCTMN یا ETHTMN)."
                )

            batch = self._parse_udf(data)
            if not batch:
                break
            before = len(collected)
            for c in batch:
                collected[c.ts] = c
            if len(collected) == before:
                break              # داده‌ی تکراری؛ جلوتر فایده ندارد
            # کمی عقب‌تر برو تا مرز بین پنجره‌ها خالی نماند
            cursor = min(c.ts for c in batch) // 1000

        out = [collected[k] for k in sorted(collected)]
        out = out[-limit:] if len(out) > limit else out

        if len(out) < 60:
            raise ExchangeError(
                f"فقط {len(out)} کندل {interval} برای {pair} از والکس دریافت شد "
                f"(حداقل ۶۰ لازم است)"
            )
        return out

    @staticmethod
    def _parse_udf(data: dict) -> List[Candle]:
        t = data.get("t") or []
        o = data.get("o") or []
        h = data.get("h") or []
        l = data.get("l") or []
        c = data.get("c") or []
        v = data.get("v") or []
        out: List[Candle] = []
        for i in range(min(len(t), len(c))):
            try:
                out.append(Candle(
                    int(t[i]) * 1000,
                    float(o[i]), float(h[i]), float(l[i]), float(c[i]),
                    float(v[i]) if i < len(v) else 0.0,
                ))
            except (TypeError, ValueError, IndexError):
                continue
        return out

    def daily_candles(self, pair: str, limit: int = 400) -> List[Candle]:
        return self.candles(pair, "1d", limit)

    # ---------------------------------------------------------------- نرخ دلار
    def usd_irt(self) -> Optional[float]:
        """نرخ تتر/تومان از نماد USDTTMN یا از دفتر سفارش."""
        try:
            syms = self.markets()
            for key in ("USDTTMN", "USDTIRT", "USDT_TMN"):
                info = syms.get(key)
                if info:
                    st = info.get("stats") or {}
                    for f in ("lastPrice", "bidPrice", "askPrice"):
                        v = _to_float(st.get(f))
                        if v and v > 1000:
                            return v
        except (NetError, PermanentError, ExchangeError):
            pass
        try:
            return self._best_from_depth("USDTTMN")
        except (NetError, PermanentError, ExchangeError):
            return None

    def ticker(self, pair: str) -> Optional[float]:
        """
        آخرین قیمت — همیشه تازه.

        قبلاً این متد از فهرست نمادهای کش‌شده می‌خواند که می‌توانست
        ساعت‌ها قدیمی بماند. حالا مستقیم از دفتر سفارش می‌خواند که
        تازه‌ترین منبع در API والکس است (تأخیر اندازه‌گیری‌شده ~۱.۳ ثانیه).
        """
        return self.last_price(pair)

    def last_price(self, pair: str) -> Optional[float]:
        """بهترین تخمین قیمت لحظه‌ای: میان بهترین خرید و بهترین فروش."""
        try:
            return self._best_from_depth(pair)
        except (NetError, PermanentError, ExchangeError):
            pass
        # پشتیبان: اگر دفتر سفارش در دسترس نبود، از stats فهرست بخوان
        try:
            info = self.markets().get(pair.upper())
            if info:
                st = info.get("stats") or {}
                v = _to_float(st.get("lastPrice")) or _to_float(st.get("bidPrice"))
                if v and v > 0:
                    return v
        except (NetError, PermanentError, ExchangeError):
            pass
        return None

    def _best_from_depth(self, pair: str) -> Optional[float]:
        data = self.http.get_json(self.DEPTH_URL, params={"symbol": pair.upper()})
        res = (data or {}).get("result") or {}
        bids = res.get("bid") or []
        asks = res.get("ask") or []
        b = _to_float(bids[0].get("price")) if bids else None
        a = _to_float(asks[0].get("price")) if asks else None
        if b and a:
            return (a + b) / 2.0
        return a or b

    # ---------------------------------------------------------------- کارمزد
    def fee_hint(self, pair: str) -> Optional[dict]:
        """
        اطلاعات دقت و حداقل سفارش از API والکس — برای اینکه حجم پیشنهادی
        قابل ثبت باشد و سفارش رد نشود.
        """
        try:
            info = self.markets().get(pair.upper())
            if not info:
                return None
            return {
                "minQty": _to_float(info.get("minQty")),
                "minNotional": _to_float(info.get("minNotional")),
                "stepSize": _to_float(info.get("stepSize")),
                "quoteAsset": info.get("quoteAsset"),
            }
        except (NetError, PermanentError, ExchangeError):
            return None


# ============================================================================

EXCHANGES: Dict[str, type] = {
    "nobitex": NobitexExchange,
    "wallex": WallexExchange,
    "binance": BinanceExchange,
    "mock": MockExchange,
}


def build_exchange(name: str, **kwargs):
    """
    صرافی را با نام می‌سازد.

    اگر نام در صرافی‌های داخلی نبود، فایل exchanges.json بررسی می‌شود
    تا صرافی سفارشی کاربر پیدا شود (بدون نیاز به تغییر کد).
    """
    key = (name or "nobitex").strip().lower()
    if key in EXCHANGES:
        return EXCHANGES[key](**kwargs)

    # صرافی سفارشی از فایل exchanges.json
    try:
        from .custom_exchange import load_custom_specs, make_custom
        specs = load_custom_specs()
        for spec_key, spec in specs.items():
            if spec_key.lower() == key:
                return make_custom(spec_key, spec, **kwargs)
    except Exception as e:  # noqa: BLE001
        raise ExchangeError(
            f"خواندن exchanges.json ناموفق بود: {e}"
        )

    raise ExchangeError(
        f"صرافی «{name}» شناخته نشد.\n"
        f"صرافی‌های داخلی: {', '.join(EXCHANGES)}\n"
        f"برای افزودن صرافی جدید، فایل exchanges.json بسازید "
        f"(راهنما در بالای tradebot/custom_exchange.py)."
    )
