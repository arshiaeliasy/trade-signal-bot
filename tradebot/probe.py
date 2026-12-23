# -*- coding: utf-8 -*-
"""
کاوش پاسخ خام یک API.

وقتی می‌خواهید صرافی جدیدی اضافه کنید، اول باید ببینید پاسخ API آن
چه شکلی است. این ابزار همین کار را می‌کند.

اجرا:
    python -m tradebot.probe "https://api.example.com/v1/klines?symbol=BTCTMN"
    python -m tradebot.probe "https://api.example.com/v1/markets" --find price
    python -m tradebot.probe "https://api.example.com/v1/markets" --depth 2 --limit 2000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tradebot.httpnet import HttpClient, NetError, PermanentError


def outline(data: Any, depth: int = 0, max_depth: int = 3, prefix: str = "") -> List[str]:
    """ساختار پاسخ را بدون چاپ همه‌ی داده نشان می‌دهد."""
    pad = "  " * depth
    out: List[str] = []
    if depth > max_depth:
        return [f"{pad}..."]

    if isinstance(data, dict):
        if not data:
            return [f"{pad}{{}}"]
        for i, (k, v) in enumerate(data.items()):
            if i >= 25:
                out.append(f"{pad}... ({len(data) - 25} کلید دیگر)")
                break
            t = type(v).__name__
            if isinstance(v, (dict, list)):
                size = len(v)
                out.append(f"{pad}{prefix}{k}: {t}[{size}]")
                out += outline(v, depth + 1, max_depth)
            else:
                sv = str(v)
                if len(sv) > 70:
                    sv = sv[:67] + "..."
                out.append(f"{pad}{prefix}{k}: {t} = {sv}")
    elif isinstance(data, list):
        if not data:
            return [f"{pad}[]"]
        out.append(f"{pad}[{len(data)} مورد]  نمونه‌ی اول:")
        out += outline(data[0], depth + 1, max_depth)
    else:
        out.append(f"{pad}{data}")
    return out


def find_paths(data: Any, needle: str, path: str = "", found: List = None,
               limit: int = 25) -> List[tuple]:
    """هر مسیری که کلیدش شامل needle باشد را پیدا می‌کند."""
    found = found if found is not None else []
    if len(found) >= limit:
        return found
    if isinstance(data, dict):
        for k, v in data.items():
            p = f"{path}.{k}" if path else k
            if needle.lower() in str(k).lower() and not isinstance(v, (dict, list)):
                found.append((p, v))
            find_paths(v, needle, p, found, limit)
    elif isinstance(data, list):
        for i, v in enumerate(data[:3]):
            find_paths(v, needle, f"{path}[{i}]", found, limit)
    return found


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="کاوش پاسخ خام یک API")
    ap.add_argument("url", help="آدرس کامل API")
    ap.add_argument("--find", help="جست‌وجوی کلیدی که شامل این متن باشد")
    ap.add_argument("--depth", type=int, default=3, help="عمق نمایش ساختار")
    ap.add_argument("--limit", type=int, default=8000, help="حداکثر بایت برای چاپ")
    ap.add_argument("--proxy", default="", help="پروکسی (socks5://... یا http://...)")
    ap.add_argument("--raw", action="store_true", help="چاپ کل پاسخ (به‌جای ساختار)")
    args = ap.parse_args(argv)

    print("=" * 78)
    print(f"  کاوش: {args.url}")
    print("=" * 78)

    http = HttpClient(proxy=args.proxy, timeout=30)
    try:
        data = http.get_json(args.url)
    except (NetError, PermanentError) as e:
        print(f"  ⛔️ دریافت ناموفق: {e}")
        print()
        print("  دلایل رایج:")
        print("   • آدرس اشتباه است یا آن مسیر وجود ندارد")
        print("   • صرافی فقط از داخل ایران در دسترس است (فیلترشکن را خاموش کنید)")
        print("   • صرافی کلید API یا هدر خاصی می‌خواهد")
        return 1

    if args.find:
        print(f"\n  جست‌وجوی «{args.find}»:")
        hits = find_paths(data, args.find)
        if not hits:
            print("  چیزی پیدا نشد.")
        for p, v in hits:
            print(f"    {p} = {v}")
        print()
        print("  مسیر پیدا‌شده را در exchanges.json در کلید ticker_path یا fx_path بگذارید.")

    if args.raw:
        text = json.dumps(data, ensure_ascii=False, indent=1)
        print(text[: args.limit])
        if len(text) > args.limit:
            print(f"\n  ... ({len(text) - args.limit} بایت دیگر بریده شد)")
    else:
        print("\n  ساختار پاسخ:")
        for line in outline(data, 1, args.depth):
            print("  " + line)

    print()
    print("=" * 78)
    print("  برای دیدن کل پاسخ: --raw")
    print("  برای پیدا کردن مسیر یک مقدار: --find price")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
