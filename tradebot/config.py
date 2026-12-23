# -*- coding: utf-8 -*-
"""
تنظیمات ربات.

ترتیب اولویت:
  ۱. متغیرهای محیطی (بالاترین اولویت — برای اجرای موقت)
  ۲. فایل config.json در پوشه‌ی ربات

فایل config.json را از config.example.json بسازید.
توکن ربات هرگز نباید در کد یا مخزن عمومی قرار بگیرد.
"""

from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import ClassVar, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# روی هاست‌هایی مثل FadeHost، پوشه‌ی کد در هر انتشار پاک می‌شود و
# فقط /data می‌ماند. اگر متغیر محیطی DATA_DIR تنظیم شده باشد،
# وضعیت و لاگ آنجا ذخیره می‌شوند تا بین انتشارها حفظ شوند.
def data_dir() -> str:
    d = os.environ.get("DATA_DIR") or os.environ.get("TRADEBOT_DATA_DIR")
    if d:
        try:
            os.makedirs(d, exist_ok=True)
            return d
        except OSError:
            pass
    return ROOT


CONFIG_PATH = os.path.join(data_dir(), "config.json")
STATE_PATH = os.path.join(data_dir(), "state.json")

# ساعت ایران. از ۲۰۲۲ ساعت تابستانی در ایران حذف شده، پس افست ثابت است.
IRAN_TZ = timezone(timedelta(hours=3, minutes=30), name="Iran")

# تایم‌فریم‌های پشتیبانی‌شده و طول هر کندل به دقیقه
INTERVAL_MINUTES = {
    "15m": 15,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}


def interval_minutes(interval: str) -> int:
    return INTERVAL_MINUTES.get((interval or "1d").strip(), 1440)


def interval_days(interval: str) -> float:
    """طول هر کندل بر حسب روز — برای تبدیل «تعداد کندل» به «روز»."""
    return interval_minutes(interval) / 1440.0


@dataclass
class SignalStream:
    """
    یک «جریان سیگنال» مستقل.

    چرا لازم است؟ کاربر می‌خواهد هم سیگنال روزانه بگیرد و هم
    تایم‌فریم کوتاه‌تر. این دو باید:
      • نمادهای خودشان را داشته باشند
      • ساعت ارسال خودشان را داشته باشند
      • مستقل از هم کار کنند (یکی خراب شود، دیگری نه)
    """
    name: str = "روزانه"
    enabled: bool = True
    interval: str = "1d"              # 15m | 1h | 4h | 1d
    pairs: List[str] = field(default_factory=list)
    push_time: str = "21:00"          # ساعت ارسال، وقت ایران
    max_hold_days: int = 20           # تعداد کندل نگه‌داری

    # --- اسکن کل بازار ---
    # اگر true باشد، به‌جای `pairs`، کل بازار تحلیل می‌شود.
    scan_all: bool = False
    # حداقل حجم ۲۴ ساعته (تومان) برای ورود به بررسی.
    # ۵۰۰ میلیون تومان یعنی نمادهایی که سفارش شما را بد پر نمی‌کنند.
    min_volume: float = 500_000_000.0
    # حداکثر چند نماد کندل‌شان گرفته شود (محدودیت سرعت و مصرف API)
    max_symbols: int = 60
    # در هر سیگنال، بهترین چند فرصت نمایش داده شود
    top_n: int = 3
    # تعداد درخواست همزمان کندل (بیش از حد = محدود شدن توسط صرافی)
    workers: int = 8
    # بودجه‌ی زمانی اسکن (ثانیه). بیشتر از این، بقیه رها می‌شوند.
    budget_seconds: float = 240.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SignalStream":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in (d or {}).items() if k in known})

    def clean_pairs(self) -> List[str]:
        return [p.strip().upper() for p in self.pairs if p and p.strip()]


def default_streams() -> List[SignalStream]:
    """
    دو جریان پیش‌فرض — هر دو روی کل بازار.

    نکته‌ی مهم درباره‌ی تایم‌فریم کوتاه:
      آزمون روی داده‌ی واقعی نشان داد ۱ ساعته زیان‌ده است (کارمزد ۳.۴٪،
      امید منفی). ولی ۴ ساعته نزدیک روزانه بود. پس برای «سیگنال کوتاه‌تر»
      پیش‌فرض را ۴ ساعته گذاشتم، نه ۱ ساعته.
    """
    return [
        SignalStream(
            name="روزانه", enabled=True, interval="1d",
            pairs=["BTCTMN", "ETHTMN", "SOLTMN"],
            push_time="21:00", max_hold_days=20,
            # کل بازار را اسکن می‌کند و ۳ فرصت برتر را می‌آورد
            scan_all=True, min_volume=500_000_000.0,
            max_symbols=60, top_n=3, workers=8, budget_seconds=240.0,
        ),
        SignalStream(
            name="چهارساعته", enabled=True, interval="4h",
            pairs=["BTCTMN", "ETHTMN"],
            push_time="09:00", max_hold_days=20,
            scan_all=True, min_volume=1_000_000_000.0,
            max_symbols=40, top_n=3, workers=8, budget_seconds=240.0,
        ),
        SignalStream(
            name="ساعتی", enabled=True, interval="1h",
            pairs=["BTCTMN", "ETHTMN", "SOLTMN"],
            push_time="09:00", max_hold_days=20,
            scan_all=True, min_volume=500_000_000.0,
            max_symbols=60, top_n=3, workers=8, budget_seconds=240.0,
        ),
    ]


@dataclass
class Config:
    # --- تلگرام ---
    telegram_token: str = ""
    # آیدی عددی شما. اگر خالی باشد، ربات به هر کسی که پیام بدهد پاسخ می‌دهد
    # (در اولین اجرا آیدی خودتان را به شما نشان می‌دهد تا اینجا بگذارید).
    telegram_user_id: int = 0
    # پروکسی برای رسیدن به api.telegram.org از ایران.
    # نمونه: "socks5://127.0.0.1:1080"  یا  "http://127.0.0.1:8080"
    telegram_proxy: str = ""

    # --- صرافی ---
    exchange: str = "wallex"           # wallex | nobitex | binance | mock
    exchange_proxy: str = ""
    # نمادهای پیش‌فرض برای صرافی پیش‌فرض (والکس).
    # نوبیتکس از BTCIRT/ETHIRT/SOLIRT استفاده می‌کند — اگر صرافی را
    # عوض کردید، نمادها را هم عوض کنید.
    pairs: List[str] = field(default_factory=lambda: ["BTCTMN", "ETHTMN", "SOLTMN"])

    # --- سرمایه و ریسک ---
    capital: float = 8_000_000.0       # مبلغ موجود برای معامله (تومان)
    risk_per_trade_pct: float = 2.0    # درصد سرمایه که در هر معامله ریسک می‌شود
    # کارمزد رفت‌وبرگشت کامل (خرید+فروش) به درصد.
    # نوبیتکس: کارمزد اسپات را از پنل خودتان چک کنید. عدد پیش‌فرض محافظه‌کارانه است.
    fee_pct: float = 0.7
    usd_irt_rate: float = 0.0          # ۰ = خودکار از صرافی؛ در غیر این صورت عدد دستی

    # --- سیگنال ---
    daily_push_time: str = "21:00"     # هر روز این ساعت به وقت ایران سیگنال بفرستد
    daily_push_enabled: bool = True
    max_hold_days: int = 20
    weight_strategy: float = 1.0       # نسبت سرمایه در هر سیگنال (۱ = کل سرمایه)

    # --- تایم‌فریم ---
    # آزمون روی داده‌ی واقعی والکس (۴ نماد، کارمزد ۰.۷٪، ریسک ۱٪):
    #   1d : میانه +۱۰.۵٪ ، امید +۰.۴۰R ، ۴ از ۴ نماد سودده ، کارمزد ۱.۵٪
    #   1h : میانه  −۴.۴٪ ، امید −۰.۲۸R ، ۰ از ۴ نماد سودده ، کارمزد ۳.۴٪
    # پس «1d» پیش‌فرض است و تغییرش توصیه نمی‌شود.
    interval: str = "1d"

    # --- جریان‌های سیگنال ---
    # اگر خالی باشد، از interval و pairs و daily_push_time بالا استفاده می‌شود
    # (رفتار قدیمی). اگر پر باشد، هر جریان مستقل کار می‌کند و می‌توانید
    # هم‌زمان سیگنال روزانه و تایم‌فریم کوتاه‌تر بگیرید.
    streams: List[dict] = field(default_factory=list)

    # --- رفتار ربات ---
    poll_timeout: int = 25             # ثانیه‌ی long-polling
    send_startup_message: bool = True

    # --- پایش پوزیشن (هشدار حد ضرر / حد سود) ---
    monitor_enabled: bool = True
    # هر چند دقیقه قیمت‌ها بررسی شوند.
    # ۵ دقیقه انتخاب شد چون کاربر می‌خواهد قیمت‌ها تازه باشند؛ با این حال
    # برای استراتژی روزانه فشار زیادی به API وارد نمی‌کند (۱۲ درخواست در ساعت).
    monitor_interval_minutes: int = 5
    # اگر کمتر از این باشد، ریسک محدود شدن توسط صرافی هست.
    # ClassVar است تا در config.json نوشته نشود (یک ثابت داخلی است، نه تنظیم کاربر).
    MONITOR_MIN_MINUTES: ClassVar[int] = 1

    # --- تازگی قیمت ---
    # کش قیمت: چند ثانیه یک قیمت معتبر بماند. کمتر = تازه‌تر ولی فشار
    # بیشتر روی API. والکس ~۱.۳ ثانیه برای هر درخواست زمان می‌برد.
    price_cache_ttl: float = 15.0
    # از این سن به بعد، قیمت «کهنه» اعلام می‌شود
    price_stale_after: float = 120.0

    # --- پیامک (اختیاری) ---
    # اگر اینترنت/VPN قطع شود، تلگرام نمی‌آید ولی پیامک می‌آید.
    # پیامک فقط برای رویدادهای مهم (حد ضرر / حد سود) فرستاده می‌شود
    # تا هزینه‌ی آن کنترل شود.
    sms_enabled: bool = False
    sms_provider: str = "kavenegar"        # kavenegar | ghasedak
    sms_api_key: str = ""
    sms_sender: str = ""                   # شماره‌ی خط فرستنده (اختیاری)
    sms_receiver: str = ""                 # شماره‌ی خودتان

    # وقتی None باشد، از آرگومان خط فرمان استفاده می‌شود
    _path: str = field(default="", repr=False)

    # ------------------------------------------------------------------ کار
    @classmethod
    def field_names(cls) -> set:
        """
        نام فیلدهای واقعی تنظیمات.

        نکته: از `dataclasses.fields` استفاده می‌کنیم نه
        `__dataclass_fields__`، چون دومی ClassVarها (ثابت‌های داخلی) را
        هم شامل می‌شود و باعث خطای غیرمنتظره هنگام خواندن فایل می‌شود.
        """
        return {f.name for f in dataclasses.fields(cls)}

    @classmethod
    def load(cls, path: str = CONFIG_PATH) -> "Config":
        data = {}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        known = cls.field_names()
        # کلیدهای ناشناخته (ثابت‌های داخلی یا کلیدهای قدیمی) نادیده گرفته می‌شوند
        cfg = cls(**{k: v for k, v in data.items() if k in known})

        # متغیرهای محیطی بر فایل اولویت دارند.
        # چرا لازم است؟ روی هاست‌هایی مثل FadeHost توکن را در پنل به‌صورت
        # متغیر محیطی می‌گذارید، نه در فایل. این‌طور توکن در مخزن کد نمی‌رود.
        env_map = {
            "telegram_token": ("TRADEBOT_TOKEN", "TELEGRAM_BOT_TOKEN",
                               "BOT_TOKEN", "TELEGRAM_TOKEN"),
            "telegram_proxy": ("TRADEBOT_PROXY", "TELEGRAM_PROXY"),
            "exchange": ("TRADEBOT_EXCHANGE",),
            "exchange_proxy": ("TRADEBOT_EXCHANGE_PROXY",),
            "interval": ("TRADEBOT_INTERVAL",),
            "sms_api_key": ("TRADEBOT_SMS_KEY",),
            "sms_receiver": ("TRADEBOT_SMS_TO",),
            "sms_sender": ("TRADEBOT_SMS_SENDER",),
        }
        for attr, envs in env_map.items():
            for env in envs:
                v = os.environ.get(env)
                if v:
                    setattr(cfg, attr, v.strip())
                    break
        # آیدی عددی کاربر
        for env in ("TRADEBOT_USER_ID", "TELEGRAM_USER_ID", "TELEGRAM_CHAT_ID"):
            uid = os.environ.get(env)
            if uid and uid.strip().lstrip("-").isdigit():
                cfg.telegram_user_id = int(uid.strip())
                break
        # سرمایه
        for env in ("TRADEBOT_CAPITAL", "CAPITAL"):
            cap = os.environ.get(env)
            if cap:
                try:
                    cfg.capital = float(cap)
                    break
                except ValueError:
                    pass
        # ریسک
        for env in ("TRADEBOT_RISK", "RISK_PCT"):
            rk = os.environ.get(env)
            if rk:
                try:
                    cfg.risk_per_trade_pct = float(rk)
                    break
                except ValueError:
                    pass
        # پیامک (کلید و شماره و خط فرستنده)
        for attr, envs in (("sms_enabled", ("TRADEBOT_SMS",)),
                           ("sms_provider", ("TRADEBOT_SMS_PROVIDER",))):
            for env in envs:
                v = os.environ.get(env)
                if v:
                    if attr == "sms_enabled":
                        cfg.sms_enabled = v.strip().lower() in ("1", "true", "yes", "on", "بله")
                    else:
                        cfg.sms_provider = v.strip().lower()
                    break
        # نمادها (با کاما)
        for env in ("TRADEBOT_PAIRS", "PAIRS"):
            pp = os.environ.get(env)
            if pp:
                cfg.pairs = [p.strip().upper() for p in pp.split(",") if p.strip()]
                break
        cfg._path = path
        # اگر کلید و شماره‌ی پیامک داده شده ولی sms_enabled صریحاً خاموش
        # نشده باشد، خودکار روشن می‌شود. این‌طور کاربر مجبور نیست دو
        # متغیر جدا بگذارد و فراموش نکند.
        sms_flag = os.environ.get("TRADEBOT_SMS")
        if (cfg.sms_api_key and cfg.sms_receiver) and sms_flag is None:
            cfg.sms_enabled = True
        return cfg

    def save(self, path: str = CONFIG_PATH) -> None:
        known = self.field_names()
        data = {k: v for k, v in asdict(self).items()
                if k in known and not k.startswith("_")}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def validate(self) -> List[str]:
        problems = []
        if not self.telegram_token or ":" not in self.telegram_token:
            problems.append(
                "توکن ربات تلگرام تنظیم نشده. در config.json مقدار telegram_token را بگذارید."
            )
        # اعتبارسنجی جریان‌های سیگنال (تایم‌فریم، نمادها، تکرار)
        problems.extend(self.validate_streams())
        if self.exchange not in ("nobitex", "wallex", "binance", "mock"):
            problems.append(
                f"صرافی «{self.exchange}» پشتیبانی نمی‌شود. "
                f"گزینه‌ها: nobitex، wallex، binance، mock"
            )
        if self.capital <= 0:
            problems.append("سرمایه باید بزرگ‌تر از صفر باشد.")
        if not (0 < self.risk_per_trade_pct <= 10):
            problems.append("ریسک هر معامله باید بین ۰ و ۱۰ درصد باشد.")
        if self.fee_pct < 0:
            problems.append("کارمزد نمی‌تواند منفی باشد.")
        if self.fee_pct >= 3.0:
            problems.append(
                f"کارمزد {self.fee_pct}٪ بسیار بالاست. هر معامله باید حداقل "
                f"{self.fee_pct * 1.5:.1f}٪ حرکت کند تا فقط سربه‌سر شود. "
                f"کارمزد واقعی را از پنل صرافی بردارید."
            )
        if self.fee_pct >= 1.5:
            problems.append(
                f"هشدار: کارمزد رفت‌وبرگشت {self.fee_pct}٪ بالاست. آزمون تاریخی "
                f"نشان داد استراتژی در این سطح هنوز مثبت است، ولی حاشیه‌ی خطا کم "
                f"می‌شود. مطمئن شوید عدد درست است."
            )
        return problems

    @property
    def pairs_clean(self) -> List[str]:
        return [p.strip().upper() for p in self.pairs if p and p.strip()]

    # ------------------------------------------------------------- جریان‌ها
    def active_streams(self) -> List[SignalStream]:
        """
        جریان‌های فعال را برمی‌گرداند.

        اگر کاربر `streams` را تنظیم نکرده باشد، یک جریان تکی از
        تنظیمات قدیمی ساخته می‌شود تا رفتار قبلی حفظ شود.
        """
        if not self.streams:
            return [SignalStream(
                name="روزانه",
                enabled=True,
                interval=self.interval,
                pairs=self.pairs_clean,
                push_time=self.daily_push_time,
                max_hold_days=self.max_hold_days,
            )]
        out = []
        for raw in self.streams:
            if not isinstance(raw, dict):
                continue
            s = SignalStream.from_dict(raw)
            if not s.pairs:
                s.pairs = self.pairs_clean
            out.append(s)
        return out

    def streams_enabled(self) -> List[SignalStream]:
        return [s for s in self.active_streams() if s.enabled and s.clean_pairs()]

    def validate_streams(self) -> List[str]:
        """
        جریان‌ها را اعتبارسنجی می‌کند.

        نکته: روی تعریف *خام* کار می‌کند، نه `active_streams()`.
        چون `active_streams` نمادهای خالی را از تنظیمات اصلی پر می‌کند و
        آن‌وقت جریان بدون نماد هرگز به‌عنوان خطا دیده نمی‌شود.
        """
        problems = []
        seen = set()
        raw_streams = self.streams if self.streams else None
        if raw_streams is None:
            # حالت تک‌جریانی قدیمی
            return self._validate_one(SignalStream(
                name="روزانه", interval=self.interval,
                pairs=self.pairs_clean, push_time=self.daily_push_time), seen, problems)

        for raw in raw_streams:
            if not isinstance(raw, dict):
                problems.append("جریان نامعتبر (باید یک شیء باشد)")
                continue
            s = SignalStream.from_dict(raw)
            self._validate_one(s, seen, problems)
        return problems

    def _validate_one(self, s: SignalStream, seen: set,
                      problems: List[str]) -> List[str]:
        if s.interval not in INTERVAL_MINUTES:
            problems.append(
                f"جریان «{s.name}»: تایم‌فریم «{s.interval}» پشتیبانی نمی‌شود "
                f"({', '.join(INTERVAL_MINUTES)})"
            )
        if not s.clean_pairs():
            problems.append(f"جریان «{s.name}»: هیچ نمادی ندارد")
        key = (s.name, s.interval)
        if key in seen:
            problems.append(f"جریان تکراری: «{s.name}» با تایم‌فریم {s.interval}")
        seen.add(key)
        if s.interval in ("15m", "1h"):
            problems.append(
                f"هشدار: جریان «{s.name}» روی تایم‌فریم {s.interval} است. "
                f"آزمون روی داده‌ی واقعی نشان داد این تایم‌فریم زیان‌ده است "
                f"(کارمزد بیشتر از سود). تایم‌فریم 4h یا 1d بهتر است."
            )
        return problems


# ----------------------------------------------------------------------------
# زمان‌بندی به وقت ایران
# ----------------------------------------------------------------------------


def parse_hhmm(s: str):
    try:
        h, m = s.split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (ValueError, AttributeError):
        pass
    return 21, 0


def next_run_at(hhmm: str, now: datetime | None = None) -> datetime:
    """زمان بعدی رسیدن به ساعت مشخص، به وقت ایران."""
    h, m = parse_hhmm(hhmm)
    now = now or datetime.now(IRAN_TZ)
    cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if cand <= now:
        cand += timedelta(days=1)
    return cand
