# -*- coding: utf-8 -*-
"""
لاگ ساده و امن.

نکته‌ی امنیتی مهم: توکن ربات هرگز نباید در لاگ بیفتد. اگر پیام لاگ شامل
توکن باشد، خودکار پاک می‌شود.
"""

from __future__ import annotations

import os
import re
import sys
import threading
from datetime import datetime

from .config import IRAN_TZ

_TOKEN_RE = re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{30,}\b")


def scrub(text: str) -> str:
    return _TOKEN_RE.sub("<TOKEN-REMOVED>", text or "")


class ErrorLog:
    """لاگ چرخشی ساده روی فایل، با پاک‌سازی توکن."""

    def __init__(self, path: str, max_bytes: int = 1_000_000, echo: bool = False):
        self.path = path
        self.max_bytes = max_bytes
        self.echo = echo
        self._lock = threading.Lock()
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)

    def _write(self, level: str, msg: str) -> None:
        line = f"{datetime.now(IRAN_TZ):%Y-%m-%d %H:%M:%S} [{level}] {scrub(str(msg))}\n"
        with self._lock:
            try:
                if os.path.exists(self.path) and os.path.getsize(self.path) > self.max_bytes:
                    os.replace(self.path, self.path + ".1")
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass
        if self.echo:
            try:
                sys.stderr.write(line)
            except Exception:
                pass

    def info(self, msg: str) -> None:
        self._write("INFO", msg)

    def warn(self, msg: str) -> None:
        self._write("WARN", msg)

    def error(self, msg: str) -> None:
        self._write("ERROR", msg)
