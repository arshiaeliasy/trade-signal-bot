# -*- coding: utf-8 -*-
"""
صرافی سفارشی — افزودن صرافی جدید بدون تغییر کد.

اگر صرافی‌ای دارید که APIاش با نوبیتکس/والکس یکی نیست، فقط یک فایل
`exchanges.json` کنار config.json بسازید و آن را تعریف کنید.

نمونه‌ی محتوا:

{
  "vallex": {
    "name": "والکس",
    "ohlc_url": "https://api.vallex.net/api/v1/udf/history",
    "ohlc_params": {"symbol": "{pair}", "resolution": "1D", "from": "{from}", "to": "{to}"},
    "candle_format": "udf",
    "ticker_url": "https://api.vallex.net/api/v1/markets",
    "ticker_path": "result.symbols.{pair}.stats.lastPrice",
    "fx_url": "https://api.vallex.net/api/v1/markets",
    "fx_path": "result.symbols.USDTTMN.stats.lastPrice",
    "pairs": ["BTCTMN", "ETHTMN"]
  }
}

شرح کلیدها:
  name          : نام نمایشی (اختیاری)
  ohlc_url      : آدرس کندل
  ohlc_params   : پارامترها. {pair}، {from}، {to} جایگزین می‌شوند
  candle_format : "udf"    -> ساختار {s, t, o, h, l, c, v} مثل نوبیتکس و والکس
                  "list"   -> آرایه‌ی [ts, open, high, low, close, volume] مثل بایننس
                  "objects"-> آرایه‌ی {time/timestamp, open, high, low, close, volume}
  ticker_url    : آدرس قیمت لحظه‌ای
  ticker_path   : مسیر رسیدن به قیمت با نقطه. {pair} جایگزین می‌شود.
                  اگر خالی باشد، از دفتر سفارش یا بسته‌ی آخرین کندل استفاده می‌شود.
  fx_url/fx_path: نرخ دلار/تومان (اختیاری)
  pairs         : نمادهای پیشنهادی برای این صرافی

برای پیدا کردن مسیر درست، پاسخ API را ببینید:
    python -m tradebot.probe <url>
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .exchanges import ExchangeError, _to_float
from .httpnet import HttpClient, NetError, PermanentError
from .strategy import Candle

CONFIG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUSTOM_PATH = os.path.join(CONFIG_DIR, "exchanges.json")


def dig(data: Any, path: str, subs: Optional[Dict[str, str]] = None) -> Any:
    """
    مسیر نقطه‌ای را در یک ساختار تودرتو دنبال می‌کند.
    نمونه: dig(d, "result.symbols.{pair}.stats.lastPrice", {"pair": "BTCTMN"})
    """
    if not path:
        return None
    p = path
    if subs:
        for k, v in subs.items():
            p = p.replace("{" + k + "}", str(v))
    cur = data
    for part in p.split("."):
        if isinstance(cur, dict):
            if part in cur:
                cur = cur[part]
            else:
                return None
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


class CustomExchange:
    """
    صرافی تعریف‌شده توسط کاربر از فایل exchanges.json.
    همان رابط سه‌متدی بقیه‌ی صرافی‌ها را پیاده می‌کند.
    """

    def __init__(self, key: str, spec: dict, http: Optional[HttpClient] = None):
        self.key = key
        self.spec = spec or {}
        self.name = self.spec.get("name") or key
        self.http = http or HttpClient()
        self.pairs = list(self.spec.get("pairs") or [])
        if not self.spec.get("ohlc_url"):
            raise ExchangeError(
                f"صرافی «{key}» در exchanges.json کلید ohlc_url ندارد."
            )

    # ---------------------------------------------------------------- کندل
    def daily_candles(self, pair: str, limit: int = 400) -> List[Candle]:
        to = int(datetime.now(timezone.utc).timestamp())
        frm = to - limit * 86400
        params = dict(self.spec.get("ohlc_params") or {
            "symbol": "{pair}", "resolution": "1D", "from": "{from}", "to": "{to}"
        })
        subs = {"pair": pair, "from": str(frm), "to": str(to)}
        for k, v in list(params.items()):
            if isinstance(v, str):
                for sk, sv in subs.items():
                    v = v.replace("{" + sk + "}", sv)
                params[k] = v

        url = self.spec["ohlc_url"]
        headers = self.spec.get("headers") or {}
        try:
            data = self.http.get_json(url, params=params, headers=headers)
        except (NetError, PermanentError) as e:
            raise ExchangeError(f"دریافت کندل {pair} از {self.name} ناموفق بود: {e}")

        # اگر پاسخ تودرتو بود، مسیر را دنبال کن
        payload = data
        root = self.spec.get("ohlc_path")
        if root:
            payload = dig(data, root)
        if payload is None:
            raise ExchangeError(
                f"{self.name}: مسیر ohlc_path نتیجه نداد. پاسخ: {str(data)[:160]}"
            )

        fmt = (self.spec.get("candle_format") or "udf").lower()
        candles = self._parse_candles(payload, fmt)
        if len(candles) < 60:
            raise ExchangeError(
                f"فقط {len(candles)} کندل روزانه برای {pair} از {self.name} "
                f"دریافت شد (حداقل ۶۰ لازم است)"
            )
        candles.sort(key=lambda c: c.ts)
        return candles

    @staticmethod
    def _parse_candles(payload: Any, fmt: str) -> List[Candle]:
        out: List[Candle] = []
        rows: List[Any] = []

        if fmt == "udf" and isinstance(payload, dict):
            if payload.get("s") not in (None, "ok"):
                return []
            t = payload.get("t") or []
            o = payload.get("o") or []
            h = payload.get("h") or []
            l = payload.get("l") or []
            c = payload.get("c") or []
            v = payload.get("v") or [0] * len(t)
            for i in range(min(len(t), len(c))):
                try:
                    out.append(Candle(int(t[i]) * 1000, float(o[i]), float(h[i]),
                                      float(l[i]), float(c[i]),
                                      float(v[i]) if i < len(v) else 0.0))
                except (TypeError, ValueError, IndexError):
                    continue
            return out

        if isinstance(payload, dict):
            for key in ("data", "result", "candles", "klines", "items", "list"):
                if isinstance(payload.get(key), list):
                    rows = payload[key]
                    break
        elif isinstance(payload, list):
            rows = payload

        for r in rows:
            try:
                if isinstance(r, (list, tuple)):
                    # [ts, open, high, low, close, volume]
                    ts = int(r[0])
                    if ts < 10 ** 11:
                        ts *= 1000
                    out.append(Candle(ts, float(r[1]), float(r[2]), float(r[3]),
                                      float(r[4]), float(r[5]) if len(r) > 5 else 0.0))
                elif isinstance(r, dict):
                    ts = (r.get("time") or r.get("timestamp") or r.get("t")
                          or r.get("openTime") or r.get("date"))
                    if isinstance(ts, str):
                        try:
                            ts = int(float(ts))
                        except ValueError:
                            ts = int(datetime.fromisoformat(
                                ts.replace("Z", "+00:00")).timestamp())
                    ts = int(ts)
                    if ts < 10 ** 11:
                        ts *= 1000
                    o = _to_float(r.get("open") or r.get("o"))
                    h = _to_float(r.get("high") or r.get("h"))
                    l = _to_float(r.get("low") or r.get("l"))
                    c = _to_float(r.get("close") or r.get("c"))
                    v = _to_float(r.get("volume") or r.get("v")) or 0.0
                    if None in (o, h, l, c):
                        continue
                    out.append(Candle(ts, o, h, l, c, v))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        return out

    # ---------------------------------------------------------------- قیمت
    def ticker(self, pair: str) -> Optional[float]:
        url = self.spec.get("ticker_url")
        path = self.spec.get("ticker_path")
        if not url or not path:
            return None
        try:
            data = self.http.get_json(url, params=self.spec.get("ticker_params") or {
                "symbol": pair}, headers=self.spec.get("headers") or {})
            v = _to_float(dig(data, path, {"pair": pair}))
            return v if v and v > 0 else None
        except (NetError, PermanentError):
            return None

    def usd_irt(self) -> Optional[float]:
        url = self.spec.get("fx_url")
        path = self.spec.get("fx_path")
        if not url or not path:
            return None
        try:
            data = self.http.get_json(url, headers=self.spec.get("headers") or {})
            v = _to_float(dig(data, path))
            return v if v and v > 1000 else None
        except (NetError, PermanentError):
            return None


# ----------------------------------------------------------------------------


def load_custom_specs(path: str = CUSTOM_PATH) -> Dict[str, dict]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except (json.JSONDecodeError, OSError) as e:
        raise ExchangeError(f"فایل exchanges.json خوانده نشد: {e}")
    # کلیدهایی که با _ شروع می‌شوند توضیحی‌اند، نه صرافی
    return {k: v for k, v in data.items()
            if not k.startswith("_") and isinstance(v, dict)}


def make_custom(key: str, spec: dict, http: Optional[HttpClient] = None) -> CustomExchange:
    return CustomExchange(key, spec, http=http)
