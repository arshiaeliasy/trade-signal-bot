# -*- coding: utf-8 -*-
"""
مدیریت واحد پول — منبع حقیقتِ واحد برای همه‌ی اعداد پیام.

مسئله‌ای که این ماژول حل می‌کند:
    جفت‌ارز BTCIRT در نوبیتکس *تومانی* قیمت‌گذاری می‌شود، ولی سرمایه‌ی
    کاربر هم تومانی است. اگر قیمت را «دلار» برچسب بزنیم، عدد ارزش سفارش
    بی‌معنا می‌شود. پس یک‌بار تصمیم می‌گیریم همه‌ی محاسبات در کدام واحد
    انجام شود و همان واحد را تا آخر پیام نگه می‌داریم.

قاعده:
    - جفت‌ارز تومانی (BTCIRT) + کاربر تومانی  ->  همه چیز تومان
    - جفت‌ارز دلاری (BTCUSDT) + نرخ دلار موجود ->  همه چیز به تومان تبدیل می‌شود
      (چون کاربر به تومان فکر می‌کند)
    - جفت‌ارز دلاری + نرخ دلار ناموجود        ->  همه چیز دلار
"""

from __future__ import annotations

from typing import Optional, Tuple

USD_QUOTES = {"USDT", "USD", "BUSD", "USDC", "DAI", "TUSD"}
RIAL_QUOTES = {"IRT", "RLS", "IRR", "TMN", "TOMAN", "RIAL"}


def split_pair(pair: str) -> Tuple[str, str]:
    """BTCIRT -> ('BTC', 'IRT')   |   BTCUSDT -> ('BTC', 'USDT')"""
    p = (pair or "").upper().replace("-", "").replace("/", "").replace("_", "")
    for q in ("USDT", "USDC", "BUSD", "TUSD", "IRT", "IRR", "RLS", "TMN", "TOMAN", "USD", "DAI"):
        if p.endswith(q) and len(p) > len(q):
            return p[: -len(q)], q
    return p, ""


def is_rial_quote(quote: str) -> bool:
    return quote.upper() in RIAL_QUOTES


def is_usd_quote(quote: str) -> bool:
    return quote.upper() in USD_QUOTES


class Quote:
    """
    واحد نمایش و تبدیل.

    unit        : "toman" یا "usd"
    usd_irt     : نرخ دلار به تومان (یا None اگر نامعلوم)
    pair_in_usd : آیا قیمت خام جفت‌ارز دلاری است؟
    """

    def __init__(self, pair: str, usd_irt: Optional[float]):
        self.pair = pair
        self.base, self.quote = split_pair(pair)
        self.usd_irt = usd_irt if (usd_irt and usd_irt > 0) else None
        self.pair_in_usd = is_usd_quote(self.quote)

        if self.pair_in_usd and self.usd_irt:
            self.unit = "toman"      # کاربر به تومان فکر می‌کند
        elif self.pair_in_usd:
            self.unit = "usd"
        else:
            self.unit = "toman"      # جفت‌ارز تومانی/ریالی

    # ------------------------------------------------------------------ تبدیل
    def to_display(self, price: Optional[float]) -> Optional[float]:
        """قیمت خام صرافی را به واحد نمایش تبدیل می‌کند."""
        if price is None:
            return None
        if self.unit == "toman" and self.pair_in_usd and self.usd_irt:
            return price * self.usd_irt
        if self.unit == "usd" and not self.pair_in_usd and self.usd_irt:
            # نظری: قیمت تومانی، نمایش دلاری
            return price / self.usd_irt
        return price

    @property
    def unit_label(self) -> str:
        return "تومان" if self.unit == "toman" else "دلار"

    @property
    def can_show_alt(self) -> bool:
        """آیا واحد دوم برای نمایش داریم؟"""
        return self.usd_irt is not None

    def alt_label(self) -> str:
        return "دلار" if self.unit == "toman" else "تومان"

    def alt_value(self, amount_display: Optional[float]) -> Optional[float]:
        """معادل در واحد دیگر."""
        if amount_display is None or not self.usd_irt:
            return None
        if self.unit == "toman":
            return amount_display / self.usd_irt
        return amount_display * self.usd_irt

    def __repr__(self) -> str:
        return f"Quote({self.pair}, unit={self.unit}, in_usd={self.pair_in_usd}, fx={self.usd_irt})"
