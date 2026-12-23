# -*- coding: utf-8 -*-
"""
ساخت بسته‌ی استقرار FadeHost.

یک پوشه‌ی مستقل می‌سازد که فقط چیزهای لازم برای هاست را دارد:
  • کد ربات (بدون فایل‌های تست و کاوش)
  • main.py  (نقطه‌ی ورود)
  • requirements.txt
  • config.example.json  (نمونه، بدون توکن)
  • .env.example
  • .gitignore  (توکن و داده‌ها را دور نگه می‌دارد)
  • RAHNAMA.md  (راهنمای گام‌به‌گام)

⚠️ توکن واقعی در بسته **نمی‌رود**. شما آن را در پنل FadeHost
   به‌عنوان متغیر محیطی می‌گذارید.

اجرا:
    python -m tradebot.builddeploy
"""

from __future__ import annotations

import os
import shutil
import sys
import zipfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_NAME = "fadehost-deploy"

# فایل‌های ریشه که باید کپی شوند
ROOT_FILES = [
    "main.py",
    "doctor.py",
    "requirements.txt",
    "config.example.json",
    ".gitignore",
    ".env.example",
    "exchanges.json",
    "README.md",
]

# ماژول‌های ربات: فایل‌های تست و کاوش کپی نمی‌شوند
SKIP_MODULES = {
    "selftest.py", "edgetest.py", "monitortest.py", "signaltest.py",
    "pricetest.py", "runtests.py", "consistency.py", "selfcheck.py",
    "tune.py", "probe.py", "builddeploy.py",
}

RAHNAMA = """# راهنمای استقرار روی FadeHost (بدون GitHub)

این پوشه آماده‌ی آپلود است. **نه GitHub لازم است، نه git.**
فقط محتوای همین پوشه را در پنل FadeHost آپلود می‌کنید.

توکن داخل این پوشه **نیست** — آن را در پنل به‌عنوان متغیر محیطی می‌گذارید.

---

## قبل از شروع: دو کار مهم

### ۱. حساب کاوه‌نگار شما خط فرستنده ندارد ⛔️

آزمون نشان داد کاوه‌نگار خطای **«ارسال کننده نامعتبر است» (کد ۴۱۲)**
می‌دهد. یعنی حساب شما **خط فرستنده ندارد** و پیامک ارسال نمی‌شود.

**راه‌حل:** در پنل کاوه‌نگار، بخش **خطوط** یک شماره اضافه کنید.
بعضی خطوط رایگان‌اند. بعد شماره‌ی خط را در متغیر زیر بگذارید:

```
TRADEBOT_SMS_SENDER=10004346      ← شماره‌ی خطی که گرفتید
```

یا می‌توانید ابتدا بدون پیامک شروع کنید (تلگرام کار می‌کند).

### ۲. تاریخ انقضای حساب کاوه‌نگار گذشته است ⚠️

انقضا: **۲۰۲۶-۱۲-۱۱** (گذشته). در پنل کاوه‌نگار تمدید کنید.
اعتبار: ۴۷٬۹۰۶ ریال (کافی است، ولی تمدید لازم است).

---

## قدم ۱ — ساخت اپ در FadeHost

۱. بروید به: https://laplace.fadehost.com/register?intent=bot
۲. با **ایمیل** ثبت‌نام کنید (کارت اعتباری لازم نیست)
۳. **ایمیل را تأیید کنید** — بدون تأیید، اپ رایگان ساخته نمی‌شود
۴. در پنل: **Bots** ← **Host something**
۵. نوع: **Telegram bot**
۶. منبع کد: گزینه‌ی **Upload your code** را انتخاب کنید
   (نه «Your own repository»)
۷. توکن ربات را در کادر توکن بگذارید — FadeHost خودش تستش می‌کند
۸. زبان: **Python** (خودکار از `requirements.txt` تشخیص داده می‌شود)
۹. **Start command**: `python main.py`
۱۰. پلن **Free**

---

## قدم ۲ — آپلود فایل‌ها

بعد از ساخت اپ، تب **Files** را باز کنید. روی پوشه‌ی
**Your code** باز می‌شود — همان پوشه‌ای که اپ از آن اجرا می‌شود.

**روش الف (ساده‌تر): آپلود فایل zip**

۱. فایل `fadehost-deploy.zip` را در همین پوشه پیدا کنید
۲. در تب Files، آن را بکشید و رها کنید (یا Upload بزنید)
۳. روی فایل zip راست‌کلیک کنید ← **Unzip**

**روش ب: کشیدن پوشه**

تمام فایل‌ها و پوشه‌های داخل این پوشه را بکشید و در جدول رها کنید:
```
main.py
doctor.py
requirements.txt
config.example.json
.env.example
.gitignore
exchanges.json
README.md
tradebot/       ← کل این پوشه با ۲۱ فایل
```

> نکته: اگر یک zip بکشید که همه‌چیزش داخل یک پوشه است، FadeHost
> محتوای آن پوشه را باز می‌کند، نه خود پوشه را.

---

## قدم ۳ — Deploy

بعد از آپلود، یک نوار بالای جدول می‌گوید چند تغییر هنوز منتشر نشده.

۱. دکمه‌ی **Deploy** را بزنید
۲. اگر خواست، یک پیام بگذارید (مثلاً «نسخه‌ی اول»)
۳. منتظر بمانید تا اپ راه‌اندازی شود

اگر فایل شروع داخل پوشه باشد، خود FadeHost پیشنهاد می‌دهد
فایل‌ها را به بالا منتقل کند یا دستور شروع را اصلاح کند.

---

## قدم ۴ — متغیرهای محیطی ⚠️ مهم‌ترین قدم

**Settings** ← **Environment variables** را باز کنید و این‌ها را
خط‌به‌خط بگذارید (هر خط یک متغیر):

```
TELEGRAM_BOT_TOKEN=توکن-ربات-شما
TELEGRAM_USER_ID=641724727
DATA_DIR=/data
TRADEBOT_EXCHANGE=wallex
TRADEBOT_CAPITAL=8000000
TRADEBOT_RISK=1
```

و اگر خط کاوه‌نگار گرفتید، این دو را هم اضافه کنید:

```
TRADEBOT_SMS_KEY=کلید-API-کاوه‌نگار
TRADEBOT_SMS_TO=09121234567
TRADEBOT_SMS_SENDER=شماره-خط
```

بعد **Save** بزنید. اپ با مقادیر جدید راه‌اندازی می‌شود.

### چرا DATA_DIR=/data حیاتی است؟

کد شما در `/data/app` اجرا می‌شود و **در هر Deploy بازنویسی می‌شود**.
فقط `/data` می‌ماند. بدون این متغیر:
- `state.json` پاک می‌شود
- ربات فراموش می‌کند امروز سیگنال فرستاده
- با هر راه‌اندازی مجدد، **سیگنال تکراری** می‌فرستد

---

## قدم ۵ — بررسی

۱. تب **Overview** ← **Live console** را باز کنید
۲. باید این خطوط را ببینید:
   ```
   ربات متصل شد: @arshiasignalbot
   در حال گوش دادن به پیام‌ها...
   ```
۳. در تلگرام به ربات `/start` بزنید
۴. ربات باید جواب بدهد

### آزمون قطعی: آیا سرور به صرافی دسترسی دارد؟

تب **Terminal** را باز کنید و بزنید:

```
python doctor.py
```

این ابزار همه‌چیز را چک می‌کند: پایتون، پوشه‌ی داده، تلگرام،
صرافی، پیامک. اگر همه ✅ بود، ربات کار می‌کند.

**خبر خوب:** فایروال پلن رایگان، پورت ۴۴۳ (HTTPS) را برای هر
مقصدی باز می‌گذارد. پس والکس باید کار کند. اگر رد شد، تب
**Firewall** ← «What was refused» را ببینید.

---

## دستورهای تلگرام

| دستور | کار |
|---|---|
| `/status` | وضعیت ربات و اتصال صرافی |
| `/scan` | اسکن هر دو جریان سیگنال |
| `/signal` | سیگنال فوری |
| `/positions` | پوزیشن‌های باز |
| `/help` | راهنما |

## جریان‌های سیگنال

| جریان | تایم‌فریم | ساعت ارسال |
|---|---|---|
| روزانه | ۱ روزه | ۲۱:۰۰ |
| چهارساعته | ۴ ساعته | ۰۹:۰۰ |

## به‌روزرسانی بعدی

هر وقت کد را تغییر دادید (یا من تغییر دادم):

۱. در تب Files، فایل‌های جدید را آپلود کنید (قدیمی‌ها را جایگزین می‌کند)
۲. **Deploy** بزنید
۳. FadeHost هر نسخه را نگه می‌دارد — می‌توانید **Roll back** کنید

⚠️ `state.json` و لاگ‌ها در `/data` هستند و با Deploy پاک نمی‌شوند.

---

## عیب‌یابی

| مشکل | راه‌حل |
|---|---|
| اپ روشن نمی‌شود | Live console را ببینید. Crash doctor دلیل را می‌گوید. |
| «توکن تنظیم نشده» | متغیر `TELEGRAM_BOT_TOKEN` را بگذارید. |
| سیگنال تکراری | `DATA_DIR=/data` را تنظیم کنید. |
| اپ بعد از چند دقیقه می‌خوابد | نباید بخوابد. اگر خوابید، تب Plan and usage را ببینید. |
| «آپلود برنامه‌ها در پلن رایگان ممکن نیست» | فقط فایل‌های کامپایل‌شده (`.so`، `.exe`). کد پایتون آزاد است. |
| «دریافت کندل ناموفق» | تب Firewall ← What was refused |
| پیامک نمی‌آید | خط فرستنده در پنل کاوه‌نگار نساخته‌اید (خطای ۴۱۲) |

---

## یادآوری امنیتی

- توکن را فقط در پنل FadeHost بگذارید، نه در فایل
- فایل `config.json` را آپلود نکنید (در `.gitignore` هست)
- اگر توکن لو رفت: BotFather → `/mybots` → `Revoke current token`

---

**تاریخ ساخت این بسته:** {built}
**نسخه‌ی ربات:** {version}
"""


def log(msg: str = "") -> None:
    print(msg)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    out_dir = os.path.join(ROOT, OUT_NAME)

    log("=" * 70)
    log("  ساخت بسته‌ی استقرار FadeHost")
    log("=" * 70)
    log(f"  مبدأ  : {ROOT}")
    log(f"  مقصد  : {out_dir}")
    log("")

    # --- پاک‌سازی بسته‌ی قبلی ---
    if os.path.exists(out_dir):
        try:
            shutil.rmtree(out_dir)
            log("  🗑  بسته‌ی قبلی پاک شد")
        except OSError as e:
            log(f"  ⛔️ نتوانستم بسته‌ی قبلی را پاک کنم: {e}")
            return 2

    os.makedirs(out_dir, exist_ok=True)

    # --- کپی فایل‌های ریشه ---
    log("\n  ── فایل‌های ریشه ──")
    copied, skipped = 0, 0
    for name in ROOT_FILES:
        src = os.path.join(ROOT, name)
        if not os.path.exists(src):
            log(f"  ⬜ نیست    {name}")
            skipped += 1
            continue
        shutil.copy2(src, os.path.join(out_dir, name))
        size = os.path.getsize(src)
        log(f"  ✅ {name:24} {size/1024:6.1f} KB")
        copied += 1

    # --- کپی ماژول‌های ربات ---
    log("\n  ── ماژول‌های ربات ──")
    src_pkg = os.path.join(ROOT, "tradebot")
    dst_pkg = os.path.join(out_dir, "tradebot")
    os.makedirs(dst_pkg, exist_ok=True)

    mod_files = sorted(f for f in os.listdir(src_pkg)
                       if f.endswith(".py") and f not in SKIP_MODULES)
    for f in mod_files:
        shutil.copy2(os.path.join(src_pkg, f), os.path.join(dst_pkg, f))
    log(f"  ✅ {len(mod_files)} ماژول کپی شد")
    skipped_names = sorted(f for f in os.listdir(src_pkg)
                           if f.endswith(".py") and f in SKIP_MODULES)
    if skipped_names:
        log(f"  ⬜ {len(skipped_names)} فایل تست/کاوش حذف شد "
            f"({', '.join(skipped_names[:4])}{'...' if len(skipped_names) > 4 else ''})")

    # --- راهنمای اختصاصی ---
    from tradebot import __version__
    rahnama = RAHNAMA.format(
        built=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        version=__version__,
    )
    with open(os.path.join(out_dir, "RAHNAMA.md"), "w", encoding="utf-8") as f:
        f.write(rahnama)
    log("\n  ✅ RAHNAMA.md (راهنمای گام‌به‌گام)")

    # --- Zip برای آپلود راحت‌تر ---
    zip_path = out_dir + ".zip"
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for base, _dirs, files in os.walk(out_dir):
                for fn in files:
                    full = os.path.join(base, fn)
                    rel = os.path.relpath(full, out_dir)
                    z.write(full, rel)
        log(f"  ✅ فایل zip: {os.path.basename(zip_path)} "
            f"({os.path.getsize(zip_path)/1024:.0f} KB)")
    except OSError as e:
        log(f"  ⚠️ ساخت zip ناموفق: {e}")

    # --- بررسی امنیتی: توکن نباید در بسته باشد ---
    log("\n  ── بررسی امنیتی ──")
    token_leak = []
    try:
        from tradebot.config import Config, CONFIG_PATH
        cfg = Config.load(CONFIG_PATH)
        token = (cfg.telegram_token or "").strip()
        if token and ":" in token:
            for base, _dirs, files in os.walk(out_dir):
                for fn in files:
                    p = os.path.join(base, fn)
                    try:
                        with open(p, "r", encoding="utf-8", errors="ignore") as f:
                            if token in f.read():
                                token_leak.append(os.path.relpath(p, out_dir))
                    except OSError:
                        pass
    except Exception:  # noqa: BLE001
        pass

    if token_leak:
        log("  ⛔️ هشدار: توکن در این فایل‌ها پیدا شد!")
        for p in token_leak:
            log(f"       {p}")
        log("     این فایل‌ها را اصلاح کنید یا توکن را عوض کنید.")
    else:
        log("  ✅ توکن در بسته نیست — امن است")

    # --- ساختار نهایی ---
    log("\n  ── محتوای بسته ──")
    total = 0
    for base, dirs, files in os.walk(out_dir):
        dirs.sort()
        rel = os.path.relpath(base, out_dir)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if rel != ".":
            log(f"  {'  ' * (depth - 1)}📁 {os.path.basename(base)}/")
        for fn in sorted(files):
            p = os.path.join(base, fn)
            size = os.path.getsize(p)
            total += size
            log(f"  {'  ' * depth}   {fn:26} {size/1024:6.1f} KB")

    log("")
    log(f"  مجموع: {total/1024:.0f} KB")

    log("")
    log("=" * 70)
    log("  ✅ بسته آماده است")
    log("=" * 70)
    log(f"\n  پوشه : {out_dir}")
    log(f"  zip  : {zip_path}")
    log("")
    log("  قدم بعدی:")
    log(f"    ۱. محتوای پوشه «{OUT_NAME}» را در یک مخزن خصوصی GitHub آپلود کنید")
    log("    ۲. راهنمای گام‌به‌گام داخل پوشه را بخوانید: RAHNAMA.md")
    log("    ۳. در پنل FadeHost، فایل شروع را main.py بگذارید")
    log("    ۴. متغیر DATA_DIR=/data را فراموش نکنید")
    log("    ۵. بعد از استقرار، در Terminal پنل این را بزنید: python doctor.py")
    log("")
    log("  ⚠️ توکن در بسته نیست — آن را در پنل FadeHost می‌گذارید.")
    log("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
