# -*- coding: utf-8 -*-
"""
کلاینت کوچک Telegram Bot API.

فقط از کتابخانه‌ی استاندارد استفاده می‌کند و از پروکسی HTTP/SOCKS5 پشتیبانی
می‌کند، چون از داخل ایران دسترسی مستقیم به api.telegram.org معمولاً بسته است.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from .httpnet import HttpClient, NetError, PermanentError

API_BASE = "https://api.telegram.org"

MAX_MESSAGE = 4096


class TelegramError(RuntimeError):
    pass


class TelegramBot:
    def __init__(self, token: str, proxy: str = "", timeout: int = 40):
        if not token or ":" not in token:
            raise TelegramError(
                "توکن ربات نامعتبر است. توکن را از @BotFather بگیرید و در config.json بگذارید."
            )
        self.token = token.strip()
        self.base = f"{API_BASE}/bot{self.token}"
        self.http = HttpClient(proxy=proxy, timeout=timeout, retries=3)
        self._me: Optional[Dict[str, Any]] = None
        self._offset = 0

    # ---------------------------------------------------------------- پایه
    def call(self, method: str, params: Optional[Dict[str, Any]] = None,
             timeout: Optional[int] = None) -> Any:
        url = f"{self.base}/{method}"
        try:
            data = self.http.get_json(url, params=params)
        except PermanentError as e:
            raise TelegramError(
                f"تلگرام درخواست را رد کرد: {e}\n"
                f"اگر خطای ۴۰۱ است، توکن اشتباه است. اگر ۴۰۴ است، متد یا آیدی گفت‌وگو غلط است."
            )
        except NetError as e:
            raise TelegramError(
                f"ارتباط با تلگرام برقرار نشد: {e}\n"
                f"از ایران معمولاً باید telegram_proxy را در config.json تنظیم کنید."
            )
        if not isinstance(data, dict) or not data.get("ok"):
            desc = (data or {}).get("description", "پاسخ نامشخص")
            code = (data or {}).get("error_code", "?")
            raise TelegramError(f"خطای تلگرام ({code}): {desc}")
        return data.get("result")

    # ---------------------------------------------------------------- متدها
    def get_me(self) -> Dict[str, Any]:
        if self._me is None:
            self._me = self.call("getMe") or {}
        return self._me

    @property
    def username(self) -> Optional[str]:
        """یوزرنیم ربات (اگر خوانده شده باشد)."""
        if self._me:
            return self._me.get("username")
        return None

    def fetch_username(self) -> Optional[str]:
        """یوزرنیم را از تلگرام می‌گیرد (با یک درخواست)."""
        try:
            return self.get_me().get("username")
        except TelegramError:
            return None

    def send_message(self, chat_id: int | str, text: str,
                     parse_mode: str = "HTML",
                     disable_notification: bool = False,
                     reply_to: Optional[int] = None) -> List[Dict[str, Any]]:
        """پیام می‌فرستد و در صورت بلند بودن، به بخش‌های مجاز تقسیم می‌کند."""
        sent = []
        for chunk in split_message(text, MAX_MESSAGE):
            params: Dict[str, Any] = {
                "chat_id": chat_id,
                "text": chunk,
                "disable_web_page_preview": "true",
            }
            if parse_mode:
                params["parse_mode"] = parse_mode
            if disable_notification:
                params["disable_notification"] = "true"
            if reply_to:
                params["reply_to_message_id"] = reply_to
            try:
                res = self.call("sendMessage", params)
            except TelegramError:
                # اگر HTML مشکل داشت، بدون قالب‌بندی دوباره تلاش می‌کنیم
                if params.pop("parse_mode", None):
                    res = self.call("sendMessage", params)
                else:
                    raise
            sent.append(res)
        return sent

    def get_updates(self, timeout: int = 25) -> List[Dict[str, Any]]:
        params = {
            "offset": self._offset,
            "timeout": timeout,
            "allowed_updates": '["message"]',
        }
        try:
            res = self.call("getUpdates", params)
        except TelegramError:
            raise
        updates = res or []
        for u in updates:
            self._offset = max(self._offset, int(u.get("update_id", 0)) + 1)
        return updates

    def set_my_commands(self, commands: List[tuple]) -> None:
        import json
        payload = json.dumps(
            [{"command": c, "description": d} for c, d in commands], ensure_ascii=False
        )
        try:
            self.call("setMyCommands", {"commands": payload})
        except TelegramError:
            pass  # اختیاری است؛ اجرای ربات را متوقف نمی‌کند

    def send_typing(self, chat_id: int | str) -> None:
        try:
            self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        except TelegramError:
            pass

    def close(self) -> None:
        pass


# ----------------------------------------------------------------------------


def split_message(text: str, limit: int = MAX_MESSAGE) -> List[str]:
    """پیام بلند را روی مرز خطوط می‌شکند تا HTML نیمه‌بریده نشود."""
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit - 20:
            if cur:
                parts.append(cur.rstrip())
            cur = ""
            # خط تکی خیلی بلند را هم بشکن
            while len(line) > limit - 20:
                parts.append(line[: limit - 20])
                line = line[limit - 20 :]
        cur += line + "\n"
    if cur.strip():
        parts.append(cur.rstrip())
    return parts
