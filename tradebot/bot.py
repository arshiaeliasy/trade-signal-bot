# -*- coding: utf-8 -*-
"""
ربات تلگرامی سیگنال ترید.

نحوه‌ی کار:
  ۱. با /start سرمایه را می‌گیرد (یا خودش پیشنهاد می‌دهد)
  ۲. با /signal روی نمادها تحلیل روزانه اجرا می‌کند
  ۳. اگر شرایط ورود کامل بود، پلن معامله را با حجم دقیق و مبالغ تومانی می‌فرستد
  ۴. اگر شرایط کامل نبود، صریح می‌گوید چه چیزی کم است (ورود بی‌دلیل نمی‌دهد)
  ۵. هر روز در ساعت تعیین‌شده خودش اسکن می‌کند

اجرا:
    python -m tradebot.bot                 # از config.json می‌خواند
    python -m tradebot.bot --exchange mock # تست آفلاین بدون اینترنت
    python -m tradebot.bot --once          # یک‌بار سیگنال بفرستد و خارج شود
    python -m tradebot.bot --test          # فقط اتصال و تنظیمات را بررسی کن
    python -m tradebot.bot --signal-text   # متن سیگنال را در ترمینال چاپ کن
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
import traceback
from dataclasses import replace
from datetime import datetime
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.config import (CONFIG_PATH, IRAN_TZ, Config, SignalStream,
                             interval_days, interval_minutes, next_run_at,
                             parse_hhmm)
from tradebot.alerts import build_sms_from_config, test_sms
from tradebot.exchanges import ExchangeError, build_exchange
from tradebot.httpnet import NetError, PermanentError
from tradebot.money import Quote, is_rial_quote, is_usd_quote, split_pair
from tradebot.monitor import (Position, PositionMonitor, positions_message)
from tradebot.pricefeed import PriceFeed, freshness_line
from tradebot.signal_format import (buy_message, esc, price, pct, fa, fa_float,
                                    qty_str, summary_message, wait_message,
                                    welcome_message, now_iran, BAR)
from tradebot.strategy import (StrategyParams, SignalPlan, analyse, check_drift,
                               size_position)
from tradebot.tgclient import TelegramBot, TelegramError
from tradebot.errors import ErrorLog


# ----------------------------------------------------------------------------
# ربات
# ----------------------------------------------------------------------------


class SignalBot:
    def __init__(self, cfg: Config, params: Optional[StrategyParams] = None,
                 verbose: bool = True):
        self.cfg = cfg
        self.verbose = verbose

        # فایل وضعیت و لاگ کنار config.json قرار می‌گیرند، نه در یک مسیر
        # ماژول‌گلوبال. این‌طور تست‌ها و اجراهای چندپروفایلی همدیگر را
        # خراب نمی‌کنند.
        cfg_dir = os.path.dirname(os.path.abspath(cfg._path or CONFIG_PATH))
        self.state_path = os.path.join(cfg_dir, "state.json")
        self.log = ErrorLog(os.path.join(cfg_dir, "bot.log"))

        self.params = params or StrategyParams(
            max_hold_days=cfg.max_hold_days, fee_pct=cfg.fee_pct
        )
        self.exchange = build_exchange(cfg.exchange)
        self.tg: Optional[TelegramBot] = None
        if cfg.telegram_token:
            self.tg = TelegramBot(cfg.telegram_token, proxy=cfg.telegram_proxy)
        self.state = self._load_state()
        self._rate: Optional[float] = None
        self._last_push_date: Optional[str] = None
        # در حالت daemon، بسته‌شدن ورودی (مثلاً وقتی پنجره‌ی ترمینال
        # ورودی ندارد) باعث خروج نمی‌شود. این برای اجرای طولانی‌مدت لازم است.
        self.daemon = False
        self.monitor = PositionMonitor(fee_pct=cfg.fee_pct)
        # لایه‌ی قیمت: کش کوتاه‌مدت + گزارش سن قیمت
        self.prices = PriceFeed(ttl=cfg.price_cache_ttl,
                                stale_after=cfg.price_stale_after)
        # کش کندل: اسکن کل بازار چند صد درخواست می‌فرستد. با کش، اسکن
        # تکراری (مثلاً /scan بعد از سیگنال روزانه) فوری می‌شود.
        from tradebot.screener import CandleCache
        self.candle_cache = CandleCache(ttl=1800.0)
        # آمار آخرین اسکن هر جریان (برای نمایش در پیام)
        self.last_scan_stats: Dict[str, dict] = {}
        # گره‌ی پیامک (اختیاری). اگر تنظیم نشده باشد None است و هیچ
        # تأثیری روی کار ربات ندارد.
        self.sms = build_sms_from_config(cfg)

    # ---------------------------------------------------------------- وضعیت
    def _load_state(self) -> dict:
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    return json.load(f) or {}
            except (json.JSONDecodeError, OSError):
                pass
        return {"open_trades": [], "history": [], "last_push": ""}

    def _save_state(self) -> None:
        try:
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.log.warn(f"ذخیره‌ی وضعیت ناموفق بود: {e}")

    # ---------------------------------------------------------------- نرخ ارز
    def usd_rate(self) -> Optional[float]:
        if self._rate is not None:
            return self._rate
        if self.cfg.usd_irt_rate and self.cfg.usd_irt_rate > 0:
            self._rate = float(self.cfg.usd_irt_rate)
            return self._rate
        try:
            r = self.exchange.usd_irt()
            if r and r > 0:
                self._rate = float(r)
                return self._rate
        except (NetError, PermanentError, ExchangeError) as e:
            self.log.warn(f"نرخ دلار دریافت نشد: {e}")
        return None

    # ---------------------------------------------------------------- تحلیل
    def analyse_pair(self, pair: str, interval: Optional[str] = None,
                     stream: Optional[SignalStream] = None
                     ) -> Tuple[Optional[SignalPlan], Optional[str]]:
        """(پلن، خطا) را برمی‌گرداند. یکی از این دو None است."""
        try:
            candles = self.candles_for(pair, interval)
        except ExchangeError as e:
            return None, str(e)
        except (NetError, PermanentError) as e:
            return None, f"خطای شبکه برای {pair}: {e}"

        base, quote = split_pair(pair)
        # پارامترها را برای این جریان کپی می‌کنیم تا max_hold_days آن اعمال شود
        params = self.params
        if stream is not None and stream.max_hold_days:
            params = replace(self.params, max_hold_days=stream.max_hold_days)
        plan = analyse(candles, params, symbol=pair)
        if plan is None:
            return None, f"تحلیل {pair} ممکن نشد (داده‌ی کافی یا نامعتبر)"

        # تایم‌فریم را روی پلن نگه می‌داریم تا در پیام و پایش درست باشد
        plan.interval = interval or self.cfg.interval or "1d"

        # قیمت‌ها دست‌نخورده می‌مانند (به ارز مظنه‌ی صرافی)؛ تبدیل واحد
        # فقط در زمان نمایش و با Quote انجام می‌شود.
        plan.base = base
        size_position(plan, capital=self.cfg.capital,
                      risk_per_trade_pct=self.cfg.risk_per_trade_pct)
        return plan, None

    def candles_for(self, pair: str, interval: Optional[str] = None):
        """
        کندل‌ها را در تایم‌فریم خواسته‌شده می‌گیرد.

        اگر صرافی از interval پشتیبانی کند (مثل والکس)، همان استفاده
        می‌شود؛ وگرنه به کندل روزانه برمی‌گردیم.
        """
        iv = interval or self.cfg.interval or "1d"
        if hasattr(self.exchange, "candles"):
            return self.exchange.candles(pair, iv, 500)
        return self.exchange.daily_candles(pair, limit=400)

    def quote_for(self, pair: str) -> Quote:
        return Quote(pair, self.usd_rate())

    def scan(self, stream: Optional[SignalStream] = None
             ) -> Tuple[List[SignalPlan], List[SignalPlan], List[str], List[Quote]]:
        """
        نمادهای یک جریان را اسکن می‌کند.

        اگر `stream.scan_all` روشن باشد، کل بازار تحلیل می‌شود:
          ۱. فیلتر رایگان از فهرست بازارها (بدون درخواست کندل)
          ۲. دریافت موازی کندل برای نمادهای باقی‌مانده
          ۳. رتبه‌بندی و انتخاب بهترین‌ها
        وگرنه فقط `stream.pairs` بررسی می‌شود.
        """
        if stream is None:
            streams = self.cfg.streams_enabled()
            stream = streams[0] if streams else self.cfg.active_streams()[0]

        if getattr(stream, "scan_all", False):
            return self.scan_market(stream)
        return self.scan_pairs(stream)

    # ------------------------------------------------------------------ ساده
    def scan_pairs(self, stream: SignalStream
                   ) -> Tuple[List[SignalPlan], List[SignalPlan], List[str], List[Quote]]:
        """اسکن فقط نمادهای مشخص‌شده."""
        ready, waiting, errors, quotes = [], [], [], []
        scale = self.cfg.weight_strategy or 1.0
        for pair in stream.clean_pairs():
            plan, err = self.analyse_pair(pair, stream.interval, stream)
            if err or plan is None:
                errors.append(err or f"{pair}: تحلیل ناموفق")
                continue
            if scale != 1.0:
                size_position(plan, capital=self.cfg.capital * scale,
                              risk_per_trade_pct=self.cfg.risk_per_trade_pct)
            quotes.append(self.quote_for(pair))
            (ready if plan.action == "BUY" else waiting).append(plan)
        ready.sort(key=lambda p: p.confidence, reverse=True)
        return ready, waiting, errors, quotes

    # ------------------------------------------------------------- کل بازار
    def scan_market(self, stream: SignalStream
                    ) -> Tuple[List[SignalPlan], List[SignalPlan], List[str], List[Quote]]:
        """
        اسکن کل بازار — سه مرحله‌ای.

        مرحله ۱ بدون هزینه‌ی کندل انجام می‌شود: فهرست بازارها آمار
        ۲۴ ساعته‌ی همه‌ی نمادها را دارد، پس نمادهای بی‌حجم و
        استیبل‌کوین و اهرمی همان‌جا حذف می‌شوند.
        """
        from tradebot import screener

        t0 = time.time()
        errors: List[str] = []

        # --- مرحله ۱: فهرست قابل معامله ---
        cands = screener.list_tradable(
            self.exchange,
            min_volume=getattr(stream, "min_volume", 0.0),
        )
        if not cands:
            return [], [], ["فهرست بازارها خوانده نشد یا نمادی واجد شرایط نبود"], []

        total_before = len(cands)
        max_syms = max(1, int(getattr(stream, "max_symbols", 60) or 60))
        # نیمه‌ی اول را بر اساس حجم می‌گیریم، نیمه‌ی دوم را نوسان ۲۴ ساعته
        by_volume = cands[:max_syms]
        if len(cands) > max_syms:
            # بقیه را بر اساس بیشترین حرکت ۲۴ ساعته اضافه می‌کنیم
            rest = sorted([c for c in cands if c not in by_volume],
                          key=lambda c: abs(c.change_24h or 0.0), reverse=True)
            extra = rest[: max(0, max_syms // 3)]
            selected = by_volume + extra
        else:
            selected = by_volume
        selected = selected[: max_syms + max_syms // 3]

        max_volume = max((c.volume_24h for c in cands), default=0.0)
        self.log.info(
            f"اسکن بازار «{stream.name}»: {total_before} نماد واجد شرایط، "
            f"{len(selected)} نماد برای بررسی کندل"
        )

        # --- مرحله ۲: دریافت موازی کندل ---
        def fetch(pair: str):
            key = f"{pair}:{stream.interval}:{getattr(stream, 'max_hold_days', 20)}"
            hit = self.candle_cache.get(key)
            if hit is not None:
                return hit
            cs = (self.exchange.candles(pair, stream.interval, 500)
                  if hasattr(self.exchange, "candles")
                  else self.exchange.daily_candles(pair, 500))
            self.candle_cache.put(key, cs)
            return cs

        pairs = [c.pair for c in selected]
        data = screener.fetch_parallel(
            pairs, fetch,
            workers=int(getattr(stream, "workers", 8) or 8),
            budget_seconds=float(getattr(stream, "budget_seconds", 240.0) or 240.0),
        )

        # --- مرحله ۳: تحلیل و رتبه‌بندی ---
        ready: List[SignalPlan] = []
        waiting: List[SignalPlan] = []
        quotes: List[Quote] = []
        by_pair = {c.pair: c for c in selected}
        scale = self.cfg.weight_strategy or 1.0

        for pair, candles in data.items():
            if not candles:
                errors.append(f"{pair}: کندل دریافت نشد")
                continue
            cand = by_pair.get(pair)
            try:
                params = replace(self.params,
                                 max_hold_days=getattr(stream, "max_hold_days", 20))
                plan = analyse(candles, params, symbol=pair)
            except Exception:  # noqa: BLE001
                errors.append(f"{pair}: خطای تحلیل")
                continue
            if plan is None:
                continue
            plan.interval = stream.interval
            plan.base = split_pair(pair)[0]
            size_position(plan, capital=self.cfg.capital * scale,
                          risk_per_trade_pct=self.cfg.risk_per_trade_pct)
            if cand is not None:
                cand.plan = plan
                cand.fetched = True
                cand.score = screener.score_plan(plan, cand, max_volume)
            quotes.append(self.quote_for(pair))
            (ready if plan.action == "BUY" else waiting).append(plan)

        # مرتب‌سازی: آماده‌ها بر اساس امتیاز
        def score_of(p) -> float:
            c = by_pair.get(p.symbol)
            return c.score if c else 0.0
        ready.sort(key=score_of, reverse=True)
        waiting.sort(key=lambda p: (len(p.blockers or []), -p.confidence))

        elapsed = time.time() - t0
        top_n = max(1, int(getattr(stream, "top_n", 3) or 3))
        # آمار اسکن را نگه می‌داریم تا در پیام نمایش داده شود
        self.last_scan_stats[stream.name] = {
            "tradable": total_before,
            "scanned": len(data),
            "elapsed": elapsed,
            "ready": len(ready),
            "waiting": len(waiting),
            "errors": len(errors),
            "cache": self.candle_cache.stats(),
        }
        self.log.info(
            f"اسکن بازار «{stream.name}» تمام شد در {elapsed:.0f}s — "
            f"{len(ready)} آماده، {len(waiting)} در انتظار"
        )
        # فقط بهترین‌ها را برمی‌گردانیم (بقیه برای شمارش لازم نیستند)
        return ready[:top_n], waiting[:max(top_n * 3, 6)], errors, quotes

    def scan_stats(self, stream_name: str) -> Optional[dict]:
        return self.last_scan_stats.get(stream_name)

    # ---------------------------------------------------------------- قیمت
    def _fetch_price(self, pair: str):
        """خواندن خام قیمت از صرافی (بدون کش)."""
        if hasattr(self.exchange, "last_price"):
            return self.exchange.last_price(pair)
        return self.exchange.ticker(pair)

    def live_price(self, pair: str, force: bool = False):
        """
        قیمت لحظه‌ای با تازگی تضمین‌شده.

        خروجی: PriceQuote یا None. با force=True کش نادیده گرفته می‌شود.
        """
        return self.prices.get(pair, self._fetch_price, force=force)

    def live_prices(self, pairs, force: bool = False):
        return self.prices.get_many(pairs, self._fetch_price, force=force)

    # ---------------------------------------------------------------- ارسال
    def send(self, text: str, notify: bool = True, critical: bool = False) -> bool:
        """
        پیام را می‌فرستد.

        critical=True یعنی رویداد مهم (حد ضرر / حد سود): در این حالت
        اگر پیامک تنظیم شده باشد، پیامک هم فرستاده می‌شود.
        """
        if not self.cfg.telegram_user_id:
            return False
        ok = False
        if self.tg:
            try:
                self.tg.send_message(self.cfg.telegram_user_id, text,
                                     disable_notification=not notify)
                ok = True
            except TelegramError as e:
                print(f"[خطای تلگرام] {e}")
                self.log.error(f"ارسال تلگرام ناموفق: {e}")
        # پیامک فقط برای رویدادهای مهم و فقط اگر تلگرام ناموفق بود یا
        # کاربر خواسته باشد. برای کنترل هزینه، پیش‌فرض «فقط مهم» است.
        if critical and self.sms is not None and self.sms.available():
            try:
                if self.sms.send(text, critical=True):
                    ok = True
                    self.log.info("هشدار مهم با پیامک هم ارسال شد")
                else:
                    self.log.warn(
                        f"ارسال پیامک ناموفق: {getattr(self.sms, 'last_error', '')}"
                    )
            except Exception as e:  # noqa: BLE001
                self.log.error(f"خطای پیامک: {e}")
        return ok

    def push_signal(self, stream: Optional[SignalStream] = None,
                    notify: bool = True) -> bool:
        """اسکن و ارسال نتیجه. اگر فرصتی باشد، جزئیات کامل می‌رود."""
        ready, waiting, errors, quotes = self.scan(stream)
        if ready:
            for plan in ready:
                self.send(self._buy_text(plan), notify)
                self._record_open(plan)
        else:
            q = quotes[0] if quotes else None
            self.send(summary_message([], waiting, errors, self.cfg.capital,
                                      self.exchange.name, now_iran(), q,
                                      stream=stream), notify)
        return bool(ready)

    def push_all_streams(self, notify: bool = True) -> Dict[str, bool]:
        """همه‌ی جریان‌های سررسیده را ارسال می‌کند. خروجی: وضعیت هر جریان."""
        out: Dict[str, bool] = {}
        for stream in self.cfg.streams_enabled():
            try:
                out[stream.name] = self.push_signal(stream, notify)
            except Exception as e:  # noqa: BLE001
                self.log.error(f"جریان «{stream.name}»: {traceback.format_exc()}")
                out[stream.name] = False
        return out

    def _buy_text(self, plan: SignalPlan) -> str:
        """
        متن سیگنال خرید، به‌همراه محافظ «قیمت کهنه».

        قیمت لحظه‌ای را از صرافی می‌پرسیم؛ اگر بازار از لحظه‌ی سیگنال
        حرکت کرده باشد، هشدار می‌دهیم تا کاربر با حد ضرر جابه‌جاشده
        وارد نشود.
        """
        q = self.quote_for(plan.symbol)
        live: Optional[float] = None
        warn: Optional[str] = None
        fresh: Optional[str] = None
        lq = self.live_price(plan.symbol)
        if lq:
            live = lq.price
            fresh = self.prices.age_text(plan.symbol)
            warn = check_drift(plan, live)
            if warn:
                self.log.warn(f"{plan.symbol}: {warn}")
            # اگر قیمت کهنه باشد، هشدار اضافه می‌کنیم
            age = self.prices.age(plan.symbol) or 0.0
            if age > self.prices.stale_after:
                extra = (f"قیمت نمایش‌داده‌شده {fresh} است — "
                         f"قبل از معامله با /scan تازه‌سازی کنید.")
                warn = (warn + " " if warn else "") + extra
        return buy_message(plan, self.cfg.capital, q, live_price=live,
                           drift_warning=warn, price_age=fresh)

    # ---------------------------------------------------------------- پوزیشن‌ها
    def _positions(self) -> List[Position]:
        """پوزیشن‌ها را از وضعیت ذخیره‌شده می‌خواند (با تحمل داده‌ی قدیمی)."""
        out: List[Position] = []
        for raw in self.state.get("open_trades", []):
            if not isinstance(raw, dict):
                continue
            pos = self._migrate_position(raw)
            if pos:
                out.append(pos)
        return out

    def _migrate_position(self, raw: dict) -> Optional[Position]:
        """
        پوزیشن‌های ذخیره‌شده با نسخه‌های قبلی ربات، فیلدهای کاملی ندارند
        (مثلاً opened_ts یا hold_days). اینجا مهاجرت می‌شوند تا ربات
        پس از به‌روزرسانی از کار نیفتد.
        """
        try:
            if "opened_ts" in raw:
                return Position.from_dict(raw)
            # نسخه‌ی قدیمی: فقط «opened» به شکل متن
            opened = raw.get("opened", "")
            ts = int(time.time() * 1000)
            try:
                dt = datetime.strptime(opened, "%Y-%m-%d %H:%M").replace(tzinfo=IRAN_TZ)
                ts = int(dt.timestamp() * 1000)
            except (ValueError, TypeError):
                pass
            return Position(
                pair=raw.get("pair", ""),
                entry=float(raw.get("entry", 0) or 0),
                stop=float(raw.get("stop", 0) or 0),
                target=float(raw.get("target", 0) or 0),
                qty=float(raw.get("qty", 0) or 0),
                risk_amount=float(raw.get("risk_amount", 0) or 0),
                opened_ts=ts,
                hold_days=int(raw.get("hold_days") or self.cfg.max_hold_days),
                base=raw.get("base", ""),
                status=raw.get("status", "open"),
            )
        except (TypeError, ValueError):
            return None

    def _save_positions(self, positions: List[Position]) -> None:
        self.state["open_trades"] = [p.to_dict() for p in positions]
        self._save_state()

    def _record_open(self, plan: SignalPlan) -> None:
        positions = self._positions()
        for p in positions:
            if p.pair == plan.symbol and p.status == "open":
                return          # قبلاً ثبت شده؛ دوباره ثبت نمی‌کنیم
        positions.append(Position(
            pair=plan.symbol,
            entry=plan.entry,
            stop=plan.stop,
            target=plan.target,
            qty=plan.qty,
            risk_amount=plan.risk_amount,
            opened_ts=int(time.time() * 1000),
            hold_days=plan.hold_days or self.cfg.max_hold_days,
            hold_bars=plan.hold_days or self.cfg.max_hold_days,
            base=plan.base,
            status="open",
            bar_minutes=interval_minutes(plan.interval or self.cfg.interval),
        ))
        self._save_positions(positions)

    def close_position(self, pair: str, price: Optional[float] = None,
                       reason: str = "بسته‌شده توسط کاربر") -> Optional[Position]:
        """پوزیشن را بسته علامت می‌زند (فقط یادداشت ربات؛ سفارشی لغو نمی‌شود)."""
        positions = self._positions()
        target = None
        for p in positions:
            if p.pair.upper() == pair.upper() and p.status == "open":
                target = p
                break
        if target is None:
            return None
        if price is None or price <= 0:
            q = self.live_price(target.pair, force=True)
            price = q.price if q else None
        price = price or target.entry
        fee = target.entry * target.qty * (self.cfg.fee_pct / 100.0)
        target.status = "closed"
        target.exit_price = price
        target.exit_reason = reason
        target.closed_ts = int(time.time() * 1000)
        target.pnl = (price - target.entry) * target.qty - fee
        target.r_final = target.r_multiple(price)
        self._save_positions(positions)
        return target

    # ---------------------------------------------------------------- پایش
    def monitor_positions(self, notify: bool = True) -> List[str]:
        """
        قیمت‌ها را می‌سنجد و در صورت رسیدن به حد ضرر/حد سود پیام می‌فرستد.
        خروجی: فهرست نوع رویدادهایی که رخ داد.
        """
        positions = self._positions()
        if not positions:
            return []
        # از لایه‌ی قیمت استفاده می‌کنیم تا قیمت هرگز کهنه نباشد
        alerts, quotes = self.monitor.evaluate_all(
            positions, lambda pair: (lambda q: q.price if q else None)(self.live_price(pair))
        )
        kinds = []
        for a in alerts:
            kinds.append(a.kind)
            # critical = پیامک هم برود (فقط برای حد ضرر/حد سود/خروج زمانی)
            self.send(a.message, notify, critical=True)
            self.log.info(f"پایش {a.position.pair}: {a.kind} @ {a.price}")
            if a.kind in ("stopped", "targeted", "time_exit"):
                # معامله بسته شد؛ بسته‌اش می‌کنیم تا هشدار تکراری نیاید
                self.close_position(a.position.pair, a.price,
                                    {"stopped": "حد ضرر", "targeted": "حد سود",
                                     "time_exit": "خروج زمانی"}[a.kind])
        if alerts:
            self._save_positions(positions)
        return kinds

    def is_monitor_due(self, now: Optional[datetime] = None) -> bool:
        if not self.cfg.monitor_enabled:
            return False
        now = now or datetime.now(IRAN_TZ)
        last = self.state.get("last_monitor")
        if not last:
            return True
        try:
            last_dt = datetime.strptime(last, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IRAN_TZ)
        except (ValueError, TypeError):
            return True
        return (now - last_dt).total_seconds() >= self.cfg.monitor_interval_minutes * 60

    def mark_monitored(self, now: Optional[datetime] = None) -> None:
        now = now or datetime.now(IRAN_TZ)
        self.state["last_monitor"] = now.strftime("%Y-%m-%d %H:%M:%S")
        self._save_state()

    # ---------------------------------------------------------------- دستورها
    def cmd_start(self, user_id: int, arg: str = "") -> str:
        return welcome_message(
            user_id, self.cfg.capital, self.exchange.name, self.cfg.pairs_clean,
            self.cfg.monitor_interval_minutes,
        )

    def cmd_capital(self) -> str:
        rate = self.usd_rate()
        lines = [
            "⚙️ <b>تنظیمات فعلی</b>",
            BAR,
            f"صرافی: <b>{self.exchange.name}</b>",
            f"تایم‌فریم: <b>{self.cfg.interval}</b>"
            + ("  ⚠️ (زیان‌ده در آزمون)" if self.cfg.interval in ("15m", "1h") else ""),
            f"سرمایه: <b>{fa(self.cfg.capital)} تومان</b>",
            f"ریسک هر معامله: <b>{fa_float(self.cfg.risk_per_trade_pct, 1)}٪</b> "
            f"(= {fa(self.cfg.capital * self.cfg.risk_per_trade_pct / 100)} تومان)",
            f"کارمزد رفت‌وبرگشت: {fa_float(self.cfg.fee_pct, 2)}٪",
            f"نمادها: {', '.join(self.cfg.pairs_clean)}",
            f"ارسال روزانه: {self.cfg.daily_push_time} به وقت ایران "
            f"({'فعال' if self.cfg.daily_push_enabled else 'خاموش'})",
            f"نرخ دلار: {fa(rate) + ' تومان' if rate else 'دریافت نشد'}",
            BAR,
            "برای تغییر مبلغ: /mablagh 5000000",
        ]
        return "\n".join(lines)

    def cmd_status(self) -> str:
        positions = self._positions()
        open_pos = [p for p in positions if p.status == "open"]
        lines = [
            "📈 <b>وضعیت ربات</b>",
            BAR,
            f"صرافی: {self.exchange.name}  |  {now_iran()}",
            f"سرمایه‌ی پایه: {fa(self.cfg.capital)} تومان",
            f"ریسک هر معامله: {fa(self.cfg.capital * self.cfg.risk_per_trade_pct / 100)} تومان",
            f"پوزیشن‌های باز: {fa(len(open_pos))}",
            f"پایش پوزیشن: {'روشن' if self.cfg.monitor_enabled else 'خاموش'}"
            f" (هر {fa(self.cfg.monitor_interval_minutes)} دقیقه)",
        ]
        if open_pos:
            lines.append("")
            stale_any = False
            for p in open_pos:
                q = self.quote_for(p.pair)
                pq = self.live_price(p.pair)
                cur_raw = pq.price if pq else None
                age = self.prices.age(p.pair)
                if age is not None and age > self.prices.stale_after:
                    stale_any = True
                line = (f"  • {esc(p.pair)} — ورود "
                        f"{price(q.to_display(p.entry))} {q.unit_label}")
                if cur_raw:
                    line += (f"  →  {p.r_multiple(cur_raw):+.2f}R  "
                             f"({fa(p.days_held())} روز)")
                lines.append(line)
            fresh = self.prices.stats()
            lines.append("")
            lines.append(
                f"تازگی قیمت: کش {fa(int(self.cfg.price_cache_ttl))} ثانیه‌ای، "
                f"{fa(fresh['network_reads'])} خواندن از شبکه"
                + ("  ⚠️ بعضی قیمت‌ها کهنه‌اند" if stale_any else "")
            )
            lines.append("برای جزئیات: /positions")
        lines.append(BAR)
        lines.append(
            "⚠️ این ربات به حساب صرافی شما متصل نیست و سفارشی ثبت یا لغو نمی‌کند. "
            "پوزیشن‌های اینجا فقط یادداشت ربات برای پایش و هشدارند."
        )
        return "\n".join(lines)

    def cmd_positions(self) -> str:
        positions = self._positions()
        open_pairs = [p.pair for p in positions if p.status == "open"]
        quotes_map = self.live_prices(open_pairs) if open_pairs else {}
        prices: Dict[str, Optional[float]] = {
            pair: (qq.price if qq else None) for pair, qq in quotes_map.items()
        }
        ages = [self.prices.age_of(qq) for qq in quotes_map.values() if qq]
        ages = [a for a in ages if a is not None]
        q = self.quote_for(positions[0].pair) if positions else Quote("", self.usd_rate())
        text = positions_message(positions, prices, q.unit_label)
        if ages:
            text += "\n" + "─" * 28 + "\n" + freshness_line(
                list(quotes_map.values()), self.prices.stale_after)
        return text

    def cmd_close(self, arg: str) -> str:
        pair = (arg or "").strip().upper()
        if not pair:
            open_pairs = [p.pair for p in self._positions() if p.status == "open"]
            if not open_pairs:
                return "هیچ پوزیشن بازی ندارید."
            return ("کدام پوزیشن بسته شود؟ نمونه:\n<code>/close "
                    + open_pairs[0] + "</code>\n\n"
                    "پوزیشن‌های باز: " + "، ".join(f"<code>{p}</code>" for p in open_pairs))
        pos = self.close_position(pair)
        if pos is None:
            return f"پوزیشنی با نماد <code>{esc(pair)}</code> پیدا نشد."
        q = self.quote_for(pos.pair)
        entry_d = q.to_display(pos.entry)
        exit_d = q.to_display(pos.exit_price)
        return "\n".join([
            "✅ <b>پوزیشن بسته شد</b>",
            f"<code>{esc(pos.pair)}</code>",
            BAR,
            f"ورود: {price(entry_d)}   |   خروج: {price(exit_d)}",
            f"نتیجه: <b>{pos.r_final:+.2f}R</b>",
            f"سود/زیان: <b>{fa(pos.pnl)}</b> ({q.unit_label})",
            BAR,
            "⚠️ یادآوری: این فقط یادداشت ربات است. <b>اگر سفارش فروش شما در "
            "صرافی ثبت نشده، همین حالا خودتان بفروشید.</b>",
            "و فراموش نکنید این معامله را در فایل اکسل هم ثبت کنید.",
        ])

    def cmd_monitor(self, arg: str) -> str:
        raw = (arg or "").strip().lower()
        if raw in ("on", "روشن", "فعال"):
            self.cfg.monitor_enabled = True
            self.cfg.save(self.cfg._path or CONFIG_PATH)
            return "✅ پایش پوزیشن روشن شد."
        if raw in ("off", "خاموش", "غیرفعال"):
            self.cfg.monitor_enabled = False
            self.cfg.save(self.cfg._path or CONFIG_PATH)
            return "⏸ پایش پوزیشن خاموش شد."
        kinds = self.monitor_positions()
        if not kinds:
            return ("🔍 پایش انجام شد. هیچ پوزیشنی به حد ضرر یا حد سود نرسیده است.\n\n"
                    f"وضعیت: {'روشن' if self.cfg.monitor_enabled else 'خاموش'} | "
                    f"هر {self.cfg.monitor_interval_minutes} دقیقه")
        return f"🔔 {len(kinds)} رویداد پایش شد: " + "، ".join(kinds)

    def cmd_scan(self, arg: str = "") -> str:
        """اسکن همه‌ی جریان‌ها، یا یکی از آن‌ها اگر نامش داده شود."""
        want = (arg or "").strip()
        streams = self.cfg.streams_enabled() or self.cfg.active_streams()
        if want:
            streams = [s for s in streams if want in s.name or want == s.interval]
            if not streams:
                names = "، ".join(f"«{s.name}»" for s in
                                  (self.cfg.streams_enabled() or self.cfg.active_streams()))
                return f"جریانی با نام «{esc(want)}» پیدا نشد.\nجریان‌ها: {names}"

        parts = []
        for s in streams:
            ready, waiting, errors, quotes = self.scan(s)
            parts.append(summary_message(
                ready, waiting, errors, self.cfg.capital, self.exchange.name,
                now_iran(), quotes[0] if quotes else None, stream=s,
                market=self.scan_stats(s.name)))
        if len(parts) > 1:
            parts.append("برای جزئیات ورود: /signal")
        return "\n\n".join(parts)

    def cmd_signal(self, arg: str = "") -> str:
        """
        سیگنال فوری برای جریان‌ها.

        اگر نمادی در بیش از یک جریان باشد، هر دو تحلیل جدا نمایش داده
        می‌شوند — چون تایم‌فریم‌ها می‌توانند نظر متفاوت بدهند.
        """
        want = (arg or "").strip()
        streams = self.cfg.streams_enabled() or self.cfg.active_streams()
        if want:
            streams = [s for s in streams if want in s.name or want == s.interval] or streams

        out = []
        for s in streams:
            ready, waiting, errors, quotes = self.scan(s)
            q0 = quotes[0] if quotes else None
            head = summary_message(ready, waiting, errors, self.cfg.capital,
                                   self.exchange.name, now_iran(), q0, stream=s,
                                   market=self.scan_stats(s.name))
            if ready:
                out.append(head)
                # برای هر فرصت آماده، پلن کامل با حجم سفارش.
                # توجه: اینجا پوزیشن «ثبت» نمی‌کنیم — چون /signal ممکن است
                # فقط برای کنجکاوی زده شود. ثبت واقعی در push_signal انجام
                # می‌شود که سیگنال رسمی است. کاربر با /positions می‌تواند
                # وضعیت واقعی را ببیند.
                for plan in ready:
                    out.append(self._buy_text(plan))
            elif waiting:
                best = waiting[0]
                out.append(head + "\n\n" + wait_message(
                    best, self.cfg.capital, self.quote_for(best.symbol)))
            else:
                out.append(head)
        return "\n\n".join(out)

    def cmd_doctor(self) -> str:
        """
        تشخیص سلامت کامل — از داخل تلگرام.

        چرا لازم است؟ کاربر FadeHost به Terminal دسترسی ندارد (پلن پولی
        است). پس تشخیص باید از داخل خود ربات قابل اجرا باشد.
        """
        try:
            from tradebot.health import diagnose
            return diagnose(self.cfg, exchange=self.exchange, tg=self.tg, bot=self)
        except Exception:  # noqa: BLE001
            self.log.error(f"doctor: {traceback.format_exc()}")
            return ("⚠️ تشخیص خطا داد:\n<code>"
                    + esc(traceback.format_exc()[-400:]) + "</code>")

    def cmd_tune(self) -> str:
        """نتیجه‌ی آزمون تاریخی — برای اینکه کاربر بداند چه انتظاری منطقی است."""
        return "\n".join([
            "🔬 <b>نتیجه‌ی آزمون استراتژی روی داده‌ی تاریخی</b>",
            BAR,
            "روی ۴ نماد (BTC، ETH، BNB، SOL) و حدود ۷ سال کندل روزانه،",
            "با ریسک ۵٪ در هر معامله (برای اینکه اثر کارمزد دیده شود):",
            "",
            "• کارمزد ۰.۲٪ رفت‌وبرگشت: <b>+۲۰۷٪</b>",
            "• کارمزد ۰.۴٪: <b>+۱۸۷٪</b>",
            "• کارمزد ۰.۷٪: <b>+۱۵۹٪</b>",
            "• کارمزد ۱.۰٪: <b>+۱۳۴٪</b>",
            "• کارمزد ۲.۰٪: <b>+۶۷٪</b>",
            "",
            "ضریب سود: حدود ۱.۶  |  بیشترین افت سرمایه: حدود ۲۴٪",
            "تعداد معاملات: حدود ۷۴ در ۷ سال (یعنی کم‌تر از یک معامله در ماه)",
            BAR,
            "<b>با ریسک ۱٪ (محافظه‌کارانه‌تر) همین استراتژی چه می‌دهد؟</b>",
            "میانه‌ی بازده حدود +۱۱٪ در ۷ سال، با افت سرمایه‌ی بسیار کمتر.",
            "یعنی ریسک بیشتر = بازده بیشتر، ولی افت بیشتر هم.",
            BAR,
            "<b>این اعداد چه معنایی دارند؟</b>",
            "۱. کارمزد صرافی شما تعیین می‌کند چقدر از این بازده به شما می‌رسد. "
            "کارمزد واقعی را دقیق در تنظیمات بگذارید.",
            "۲. افت ۲۴٪ طبیعی است. اگر تحمل دیدنش را ندارید، ریسک را کم کنید.",
            "۳. <b>مهم:</b> فقط نگه‌داشتن BTC در همان بازه بازده بسیار بیشتری می‌داد. "
            "این سیستم برای «کاهش نوسان و افت سرمایه» است، نه برای «بیشترین سود». "
            "اگر هدف شما بیشترین سود است، خرید و نگه‌داری ساده بهتر عمل می‌کند.",
            "۴. این نتایج مربوط به گذشته است. آینده می‌تواند متفاوت باشد.",
            "۵. نماد XRP در همین آزمون زیان‌ده بود (−۱۰٪). این استراتژی روی همه‌ی "
            "نمادها کار نمی‌کند. با /scan ببینید کدام نماد برای شما بهتر است.",
        ])

    def cmd_mablagh(self, arg: str) -> str:
        raw = (arg or "").replace(",", "").replace("٬", "").strip()
        raw = raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if not raw:
            return ("مبلغ را بنویسید. نمونه:\n<code>/mablagh 5000000</code>\n"
                    "یا با پسوند میلیون: <code>/mablagh 5m</code>")
        mult = 1.0
        low = raw.lower()
        if low.endswith("m") or low.endswith("میلیون"):
            mult = 1_000_000.0
            raw = low.rstrip("m").replace("میلیون", "").strip()
        try:
            val = float(raw) * mult
        except ValueError:
            return "عدد نامعتبر. نمونه: <code>/mablagh 5000000</code>"
        if val < 500_000:
            return ("مبلغ کمتر از ۵۰۰ هزار تومان برای این استراتژی عملاً کار نمی‌کند: "
                    "کارمزد و حد ضرر، سود را می‌خورند.")
        if val > 10_000_000_000:
            return "عدد بیش از حد بزرگ است. مطمئنید دوباره امتحان کنید."
        self.cfg.capital = val
        self.cfg.save(self.cfg._path or CONFIG_PATH)
        risk = val * self.cfg.risk_per_trade_pct / 100
        return (f"✅ سرمایه روی <b>{fa(val)} تومان</b> تنظیم شد.\n"
                f"ریسک هر معامله: <b>{fa(risk)} تومان</b> "
                f"({fa_float(self.cfg.risk_per_trade_pct, 1)}٪)\n\n"
                f"با /signal سیگنال بگیرید.")

    # ---------------------------------------------------------------- حلقه
    def handle_update(self, upd: dict) -> None:
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        from_id = (msg.get("from") or {}).get("id")
        if not text or not chat_id or from_id is None:
            return

        # قفل امنیتی: اگر آیدی تنظیم شده، فقط همان کاربر مجاز است
        if self.cfg.telegram_user_id and from_id != self.cfg.telegram_user_id:
            try:
                if self.tg:
                    self.tg.send_message(
                        chat_id,
                        "⛔️ این ربات خصوصی است.\n"
                        f"آیدی عددی شما: <code>{from_id}</code>",
                    )
            except TelegramError:
                pass
            self.log.warn(f"تلاش دسترسی غیرمجاز از آیدی {from_id}")
            return

        parts = text.split(maxsplit=1)
        cmd = parts[0].lower().split("@")[0]
        arg = parts[1] if len(parts) > 1 else ""

        handler = {
            "/start": lambda: self.cmd_start(from_id, arg),
            "/help": lambda: self.cmd_start(from_id, arg),
            "/signal": lambda: self.cmd_signal(arg),
            "/scan": lambda: self.cmd_scan(arg),
            "/positions": self.cmd_positions,
            "/pos": self.cmd_positions,
            "/close": lambda: self.cmd_close(arg),
            "/monitor": lambda: self.cmd_monitor(arg),
            "/capital": self.cmd_capital,
            "/status": self.cmd_status,
            "/tune": self.cmd_tune,
            "/doctor": self.cmd_doctor,
            "/health": self.cmd_doctor,
            "/mablagh": lambda: self.cmd_mablagh(arg),
        }.get(cmd)

        if handler is None:
            if not cmd.startswith("/"):
                return
            self._reply(chat_id, "دستور شناخته نشد. /help را بزنید.")
            return

        if self.tg:
            self.tg.send_typing(chat_id)
        try:
            reply = handler()
        except (ExchangeError, NetError, PermanentError) as e:
            self.log.error(f"{cmd}: {e}")
            reply = f"⚠️ خطا:\n<code>{str(e)[:500]}</code>"
        except Exception as e:  # noqa: BLE001
            self.log.error(f"{cmd}: {traceback.format_exc()}")
            reply = f"⚠️ خطای پیش‌بینی‌نشده:\n<code>{str(e)[:300]}</code>"
        self._reply(chat_id, reply)

    def _reply(self, chat_id, text: str) -> None:
        if not self.tg:
            print(text)
            return
        try:
            self.tg.send_message(chat_id, text)
        except TelegramError as e:
            self.log.error(f"پاسخ ناموفق: {e}")
            print(f"[خطای ارسال] {e}")

    def _autodiscover_user(self) -> None:
        """
        اگر آیدی عددی کاربر تنظیم نشده باشد، از پیام‌های ربات پیدایش می‌کند.

        چرا لازم است؟ روی هاست، شما توکن را در پنل می‌گذارید ولی آیدی
        عددی خودتان را نمی‌دانید. این تابع یک‌بار پیام‌های ربات را
        می‌خواند و آیدی را ذخیره می‌کند تا ربات فقط برای شما کار کند.
        """
        if self.cfg.telegram_user_id or not self.tg:
            return
        try:
            updates = self.tg.get_updates(timeout=2)
        except TelegramError as e:
            self.log.warn(f"خواندن پیام‌ها برای شناسایی کاربر ناموفق: {e}")
            return
        found = {}
        for u in updates:
            msg = u.get("message") or u.get("edited_message") or {}
            frm = msg.get("from") or {}
            uid = frm.get("id")
            if uid:
                found[uid] = frm.get("first_name", "")
        if len(found) == 1:
            uid = list(found)[0]
            self.cfg.telegram_user_id = uid
            try:
                self.cfg.save(self.cfg._path or CONFIG_PATH)
            except OSError:
                pass
            self.log.info(f"آیدی کاربر شناسایی و ذخیره شد: {uid}")
            print(f"✅ آیدی کاربر شناسایی شد: {uid} ({found[uid]})")
            try:
                self.send("🤖 ربات راه افتاد و آیدی شما را ذخیره کرد.\n"
                          "از این به بعد فقط برای شما پیام می‌فرستد.\n\n"
                          "برای دیدن وضعیت: /status\n"
                          "برای سیگنال فوری: /signal")
            except Exception:  # noqa: BLE001
                pass
        elif len(found) > 1:
            self.log.warn(
                f"{len(found)} کاربر به ربات پیام داده‌اند. "
                f"برای امنیت، telegram_user_id را دستی در config.json بگذارید."
            )

    def run(self) -> None:
        if not self.tg:
            print("توکن ربات تنظیم نشده. ابتدا config.json را بسازید.")
            return

        # در حالت daemon، خروجی را به فایل می‌فرستیم تا در اجرای
        # طولانی‌مدت و بی‌ترمینال، چیزی گم نشود.
        if self.daemon:
            self._redirect_output()
        me = self.tg.get_me()
        print(f"ربات متصل شد: @{me.get('username')}  ({me.get('first_name')})")

        # اگر آیدی کاربر تنظیم نشده باشد، از پیام‌های ربات پیدایش می‌کنیم
        if not self.cfg.telegram_user_id:
            print("آیدی کاربر تنظیم نشده — در حال شناسایی از پیام‌های ربات...")
            self._autodiscover_user()
        if not self.cfg.telegram_user_id:
            print("هشدار: telegram_user_id تنظیم نشده. ربات به همه پاسخ می‌دهد.")
            print("در تلگرام به ربات /start بزنید تا آیدی شما ثبت شود.")
            print("با /start آیدی خودتان را ببینید و در config.json بگذارید.")
        self.tg.set_my_commands([
            ("signal", "تحلیل فوری و سیگنال خرید یا صبر"),
            ("scan", "اسکن همه‌ی نمادها"),
            ("positions", "پوزیشن‌های باز و نتیجه‌ی لحظه‌ای"),
            ("close", "بستن یک پوزیشن"),
            ("monitor", "بررسی فوری حد ضرر و حد سود"),
            ("mablagh", "تغییر مبلغ سرمایه"),
            ("capital", "نمایش تنظیمات"),
            ("status", "وضعیت ربات و معاملات باز"),
            ("tune", "نتیجه‌ی آزمون تاریخی استراتژی"),
            ("doctor", "تشخیص سلامت ربات و اتصال‌ها"),
            ("help", "راهنما"),
        ])

        if self.cfg.send_startup_message and self.cfg.telegram_user_id:
            self.send("🤖 ربات روشن شد.\n" + now_iran() + "\n\nبرای سیگنال: /signal")

        next_push = self.next_push_time()
        print(f"ارسال روزانه‌ی بعدی: {next_push.strftime('%Y-%m-%d %H:%M')} (وقت ایران)")
        print("در حال گوش دادن به پیام‌ها... (Ctrl+C برای خروج)")

        while True:
            try:
                updates = self.tg.get_updates(timeout=self.cfg.poll_timeout)
                for u in updates:
                    try:
                        self.handle_update(u)
                    except Exception:
                        self.log.error(f"پردازش به‌روزرسانی: {traceback.format_exc()}")
            except TelegramError as e:
                self.log.error(f"getUpdates: {e}")
                print(f"[شبکه] {e}", flush=True)
                time.sleep(5)
            except EOFError:
                # ورودی استاندارد بسته شده (اجرای پس‌زمینه یا بدون ترمینال).
                # در حالت daemon ادامه می‌دهیم؛ وگرنه خارج می‌شویم.
                if self.daemon:
                    time.sleep(1)
                    continue
                print("\nورودی بسته شد. خروج.")
                return
            except KeyboardInterrupt:
                print("\nخروج.")
                return
            except Exception:
                self.log.error(traceback.format_exc())
                time.sleep(5)

            # ارسال زمان‌بندی‌شده — هر جریان مستقل
            # اگر جریان تعریف نشده باشد، از کلید قدیمی daily_push_enabled
            # پیروی می‌کنیم تا رفتار نسخه‌های قبلی حفظ شود.
            now = datetime.now(IRAN_TZ)
            push_enabled = bool(self.cfg.streams) or self.cfg.daily_push_enabled
            if push_enabled:
                for stream in self.cfg.streams_enabled():
                    if not self.is_stream_due(stream, now):
                        continue
                    try:
                        sent = self.push_signal(stream)
                        print(f"[{now:%Y-%m-%d %H:%M}] جریان «{stream.name}» "
                              f"({stream.interval}): "
                              f"{'سیگنال خرید' if sent else 'بدون سیگنال'}", flush=True)
                        # تاریخ ثبت می‌شود تا همان روز دوباره ارسال نشود —
                        # فقط در صورت موفقیت، تا در خطای موقت فردا دوباره تلاش شود
                        self.mark_stream_pushed(stream, now)
                    except Exception:  # noqa: BLE001
                        self.log.error(f"جریان «{stream.name}»: {traceback.format_exc()}")
                        # ثبت نمی‌کنیم؛ دور بعدی حلقه دوباره تلاش می‌کند

            # پایش پوزیشن‌ها — هشدار حد ضرر / حد سود
            if self.is_monitor_due():
                try:
                    kinds = self.monitor_positions()
                    if kinds:
                        self.send("🔔 <b>رویداد پایش:</b> " + "، ".join(kinds))
                    self.mark_monitored()
                except Exception as e:
                    self.log.error(f"پایش پوزیشن: {e}")
                    # حتی در خطا زمان را ثبت می‌کنیم تا هر دور حلقه تلاش نکند
                    self.mark_monitored()

    # ---------------------------------------------------------------- زمان‌بندی
    def _redirect_output(self) -> None:
        """
        خروجی استاندارد را به فایل لاگ می‌فرستد.

        در حالت daemon ترمینالی وجود ندارد، پس بدون این کار هیچ ردی از
        کارکرد ربات نمی‌ماند. اگر بازکردن فایل ناموفق بود، بی‌صدا رد
        می‌شویم — لاگ نباید مانع کار ربات شود.
        """
        try:
            logs_dir = os.path.join(os.path.dirname(self.state_path), "logs")
            os.makedirs(logs_dir, exist_ok=True)
            path = os.path.join(logs_dir, f"bot_{datetime.now(IRAN_TZ):%Y%m%d}.log")
            handle = open(path, "a", encoding="utf-8", buffering=1)
            os.dup2(handle.fileno(), 1)
            os.dup2(handle.fileno(), 2)
            self.log.info(f"--- شروع اجرا (daemon) | لاگ: {path} ---")
            print(f"--- شروع اجرا {datetime.now(IRAN_TZ):%Y-%m-%d %H:%M:%S} ---", flush=True)
        except (OSError, ValueError, AttributeError):
            pass

    def _push_key(self, stream: SignalStream) -> str:
        """کلید ذخیره‌ی زمان آخرین ارسال هر جریان."""
        return f"last_push::{stream.name}::{stream.interval}"

    def _has_stream_keys(self) -> bool:
        """آیا هیچ جریانی زمان ارسال خودش را ثبت کرده؟"""
        return any(str(k).startswith("last_push::") for k in self.state)

    def last_push_dt(self, stream: Optional[SignalStream] = None) -> Optional[datetime]:
        """
        زمان آخرین ارسال.

        اگر stream داده شود، زمان همان جریان خوانده می‌شود؛ وگرنه
        کلید قدیمی «last_push» برای سازگاری با نسخه‌های قبلی.
        """
        if stream is None:
            raw = (self.state.get("last_push") or "").strip()
        else:
            raw = (self.state.get(self._push_key(stream)) or "").strip()
            # سازگاری با نسخه‌های قبل از چند‌جریانی: فقط اگر هیچ کلید
            # مخصوص جریانی وجود نداشته باشد، به کلید قدیمی نگاه می‌کنیم.
            #
            # چرا این شرط مهم است؟ بدون آن، ارسال جریان اول کلید قدیمی
            # را می‌نوشت و جریان دوم فکر می‌کرد امروز ارسال شده — یعنی
            # یک جریان، جریان دیگر را بی‌صدا سرکوب می‌کرد.
            if not raw and not self._has_stream_keys():
                raw = (self.state.get("last_push") or "").strip()
        if not raw:
            return None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(raw, fmt).replace(tzinfo=IRAN_TZ)
            except ValueError:
                continue
        return None

    def is_stream_due(self, stream: SignalStream,
                      now: Optional[datetime] = None) -> bool:
        """
        آیا این جریان سررسید شده و هنوز امروز ارسال نشده؟

        اگر ربات چند دقیقه بعد از ساعت تعیین‌شده روشن شود، همان لحظه
        ارسال می‌کنیم تا یک روز کامل از دست نرود.
        """
        now = now or datetime.now(IRAN_TZ)
        h, m = parse_hhmm(stream.push_time)
        todays = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if now < todays:
            return False
        last = self.last_push_dt(stream)
        return last is None or last < todays

    def mark_stream_pushed(self, stream: SignalStream,
                           now: Optional[datetime] = None) -> None:
        now = now or datetime.now(IRAN_TZ)
        self.state[self._push_key(stream)] = now.strftime("%Y-%m-%d %H:%M:%S")
        # کلید قدیمی را هم به‌روز نگه می‌داریم
        self.state["last_push"] = now.strftime("%Y-%m-%d %H:%M")
        self._save_state()

    def next_stream_time(self, stream: SignalStream,
                         now: Optional[datetime] = None) -> datetime:
        now = now or datetime.now(IRAN_TZ)
        if self.is_stream_due(stream, now):
            return now
        return next_run_at(stream.push_time, now)

    # ------------------------------------------------- سازگاری با نسخه‌ی قبل
    def is_push_due(self, now: Optional[datetime] = None) -> bool:
        streams = self.cfg.streams_enabled()
        if streams:
            return any(self.is_stream_due(s, now) for s in streams)
        return self.is_stream_due(self.cfg.active_streams()[0], now)

    def next_push_time(self, now: Optional[datetime] = None) -> datetime:
        now = now or datetime.now(IRAN_TZ)
        streams = self.cfg.streams_enabled()
        if not streams:
            streams = self.cfg.active_streams()
        return min(self.next_stream_time(s, now) for s in streams)



# ----------------------------------------------------------------------------
# خط فرمان
# ----------------------------------------------------------------------------


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(
        description="ربات تلگرامی سیگنال ترید (روزانه، برای صرافی‌های ایرانی)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("--config", default=CONFIG_PATH)
    ap.add_argument("--exchange", help="nobitex | binance | mock (روی فایل تنظیمات اولویت دارد)")
    ap.add_argument("--pairs", help="نمادها با کاما، مثل BTCIRT,ETHIRT")
    ap.add_argument("--capital", type=float, help="سرمایه به تومان")
    ap.add_argument("--risk", type=float, help="ریسک هر معامله به درصد")
    ap.add_argument("--fee", type=float, help="کارمزد رفت‌وبرگشت به درصد")
    ap.add_argument("--interval", help="تایم‌فریم: 15m | 1h | 4h | 1d")
    ap.add_argument("--monitor-interval", type=int, dest="monitor_interval",
                    help="هر چند دقیقه پوزیشن‌ها پایش شوند")
    ap.add_argument("--test", action="store_true", help="فقط بررسی تنظیمات و اتصال‌ها")
    ap.add_argument("--signal-text", action="store_true",
                    help="متن سیگنال را در ترمینال چاپ کن (بدون تلگرام)")
    ap.add_argument("--once", action="store_true", help="یک‌بار سیگنال بفرست و خارج شو")
    ap.add_argument("--daemon", action="store_true",
                    help="حالت سرویس: هرگز به‌خاطر بسته‌شدن ورودی خروجی نمی‌کند")
    ap.add_argument("--test-sms", action="store_true", help="آزمون ارسال پیامک")
    ap.add_argument("--discover", action="store_true",
                    help="بررسی کدام صرافی از سیستم شما در دسترس است")
    args = ap.parse_args(argv)

    cfg = Config.load(args.config)
    if args.exchange:
        cfg.exchange = args.exchange
    if args.pairs:
        cfg.pairs = [p.strip() for p in args.pairs.split(",")]
    if args.capital:
        cfg.capital = args.capital
    if args.risk:
        cfg.risk_per_trade_pct = args.risk
    if args.fee is not None:
        cfg.fee_pct = args.fee
    if args.interval:
        cfg.interval = args.interval
    if args.monitor_interval:
        cfg.monitor_interval_minutes = args.monitor_interval

    print("=" * 70)
    print("  بررسی تنظیمات")
    print("=" * 70)
    print(f"  فایل تنظیمات : {args.config}  ({'موجود' if os.path.exists(args.config) else 'ساخته نشده'})")
    print(f"  صرافی        : {cfg.exchange}")
    print(f"  نمادها       : {', '.join(cfg.pairs_clean)}")
    print(f"  تایم‌فریم     : {cfg.interval}"
          + ("  ⚠️ آزمون نشان داد زیان‌ده است" if cfg.interval in ("15m", "1h") else ""))
    print(f"  سرمایه       : {cfg.capital:,.0f} تومان")
    print(f"  ریسک هر معامله: {cfg.risk_per_trade_pct}%  (= {cfg.capital * cfg.risk_per_trade_pct / 100:,.0f} تومان)")
    print(f"  کارمزد رفت‌وبرگشت: {cfg.fee_pct}%")
    print(f"  پروکسی تلگرام: {cfg.telegram_proxy or 'ندارد'}")
    print(f"  پایش پوزیشن  : {'روشن' if cfg.monitor_enabled else 'خاموش'}"
          f" (هر {cfg.monitor_interval_minutes} دقیقه)")
    sms_alerter = build_sms_from_config(cfg)
    print(f"  پیامک        : {sms_alerter.describe() if sms_alerter else 'غیرفعال'}")
    print()

    if args.discover:
        from tradebot.discover import main as discover_main
        return discover_main(["--only", cfg.exchange] if cfg.exchange != "mock" else [])

    if args.test_sms:
        return test_sms(sms_alerter)

    problems = cfg.validate()
    for p in problems:
        print(f"  ⚠️  {p}")

    # در حالت --test یا --discover، نبود توکن تلگرام مانع کار نیست:
    # هدف این حالت‌ها بررسی صرافی و شبکه است، نه ارسال پیام.
    blocking = [p for p in problems if "توکن ربات" not in p]
    if blocking and not (args.test or args.discover or args.signal_text
                         or args.exchange == "mock"):
        print("\nابتدا مشکلات بالا را برطرف کنید.")
        return 2
    if not blocking:
        print("  ✅ تنظیمات بدون ایراد")

    params = StrategyParams(max_hold_days=cfg.max_hold_days, fee_pct=cfg.fee_pct)
    bot = SignalBot(cfg, params)
    bot.daemon = bool(args.daemon)

    if args.test:
        print("\n" + "=" * 70)
        print("  بررسی اتصال‌ها")
        print("=" * 70)
        try:
            me = bot.tg.get_me() if bot.tg else None
            print(f"  تلگرام: {'✅ متصل — @' + str(me.get('username')) if me else '⛔️ توکن تنظیم نشده'}")
        except TelegramError as e:
            print(f"  تلگرام: ⛔️ {e}")
        rate = bot.usd_rate()
        print(f"  نرخ دلار: {'✅ ' + format(rate, ',.0f') + ' تومان' if rate else '⚠️ دریافت نشد'}")
        ok_pairs = 0
        for pair in cfg.pairs_clean:
            try:
                c = bot.exchange.daily_candles(pair, limit=120)
                print(f"  {pair}: ✅ {len(c)} کندل روزانه، آخرین بسته‌شدن "
                      f"{datetime.fromtimestamp(c[-1].ts/1000, IRAN_TZ):%Y-%m-%d}")
                ok_pairs += 1
            except Exception as e:
                print(f"  {pair}: ⛔️ {str(e)[:160]}")
        print(f"\n  نتیجه: {ok_pairs}/{len(cfg.pairs_clean)} نماد در دسترس")
        return 0 if ok_pairs else 3

    if args.signal_text:
        ready, waiting, errors, quotes = bot.scan()
        print("\n" + "=" * 70)
        print("  نتیجه‌ی اسکن (فقط نمایش، چیزی ارسال نشد)")
        print("=" * 70)
        if ready:
            for plan in ready:
                print(buy_message(plan, cfg.capital, bot.quote_for(plan.symbol)))
                print()
        elif waiting:
            best = max(waiting, key=lambda p: p.confidence)
            print(wait_message(best, cfg.capital, bot.quote_for(best.symbol)))
            print()
        if not ready and not waiting:
            print(summary_message([], [], errors, cfg.capital, bot.exchange.name,
                                  now_iran(), quotes[0] if quotes else None))
        elif errors:
            print("\n⚠️ خطاها:")
            for e in errors:
                print(f"  • {e}")
        return 0

    if args.once:
        sent = bot.push_signal()
        print("سیگنال ارسال شد." if sent else "سیگنالی برای ارسال نبود.")
        return 0

    bot.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
