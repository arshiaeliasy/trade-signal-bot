# -*- coding: utf-8 -*-
"""
اجرای همه‌ی آزمون‌ها با یک دستور.

    python -m tradebot.runtests

خروجی صفر یعنی همه‌چیز سالم است.
"""

from __future__ import annotations

import os
import subprocess
import sys

MODULES = [
    ("selftest", "تست یکپارچه‌ی مسیر کامل (سیگنال، ارسال، دستورها، امنیت)"),
    ("edgetest", "آزمون لبه‌ها، داده‌ی خراب و fuzz"),
    ("consistency", "سازگاری سیگنال زنده با شبیه‌ساز تاریخی"),
    ("monitortest", "پایش پوزیشن، صرافی‌ها و اطلاع‌رسانی"),
    ("signaltest", "ارزیاب سیگنال (تجزیه، بازپخش، تشخیص اول حد ضرر/حد سود)"),
    ("pricetest", "تازگی قیمت (کش، انقضا، قطعی شبکه، تشخیص کهنگی)"),
    ("screentest", "موتور اسکن کل بازار (فیلتر، موازی‌سازی، امتیازدهی)"),
]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    results = []

    for mod, desc in MODULES:
        print("\n" + "#" * 78)
        print(f"#  {desc}")
        print("#" * 78)
        proc = subprocess.run(
            [sys.executable, "-m", f"tradebot.{mod}"],
            cwd=root, env=env, capture_output=True, text=True, encoding="utf-8",
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        # فقط خلاصه را چاپ کن، جزئیات را ذخیره کن
        tail = [l for l in out.splitlines() if l.strip().startswith("نتیجه") or "❌" in l or "💥" in l]
        for l in tail:
            print("  " + l.strip())
        results.append((mod, proc.returncode, tail))

    print("\n" + "=" * 78)
    print("  خلاصه‌ی نهایی")
    print("=" * 78)
    failed = 0
    for mod, code, tail in results:
        mark = "✅" if code == 0 else "❌"
        summary = tail[0].strip() if tail else "بدون خلاصه"
        print(f"  {mark} {mod:<14} {summary}")
        if code != 0:
            failed += 1
    print("=" * 78)
    print("  همه‌ی آزمون‌ها موفق بودند." if not failed else f"  {failed} ماژول ناموفق.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
