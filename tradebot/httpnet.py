# -*- coding: utf-8 -*-
"""
لایه‌ی شبکه بدون وابستگی بیرونی.

چرا خودمان نوشتیم؟ چون در این محیط نه `requests` نصب است و نه دسترسی به pip
تضمین‌شده. با کتابخانه‌ی استاندارد پایتون کار می‌کنیم تا ربات روی هر سیستمی
بدون نصب چیزی اجرا شود.

نکته‌ی مهم برای کاربران ایران: `api.telegram.org` اغلب بدون پروکسی در دسترس
نیست. این ماژول هم پروکسی HTTP و هم SOCKS5 را پشتیبانی می‌کند.
"""

from __future__ import annotations

import json
import socket
import ssl
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional


class NetError(RuntimeError):
    """خطای شبکه‌ای که ارزش تلاش دوباره دارد."""


class PermanentError(RuntimeError):
    """خطایی که تلاش دوباره فایده ندارد (مثلاً توکن غلط)."""


# ----------------------------------------------------------------------------
# پروکسی SOCKS5
# ----------------------------------------------------------------------------


class Socks5Connection(socket.socket):
    """
    سوکت SOCKS5 دستی. urllib خودش SOCKS را پشتیبانی نمی‌کند و
    PySocks هم نصب نیست، پس هندشیک را خودمان انجام می‌دهیم.
    """

    def __init__(self, proxy_host, proxy_port, dest_host, dest_port, timeout=20):
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.settimeout(timeout)
        self.connect((proxy_host, proxy_port))

        # مرحله ۱: احراز هویت «بدون نام کاربری»
        self.sendall(b"\x05\x01\x00")
        resp = self._recv_exact(2)
        if resp[0] != 0x05:
            raise NetError("پروکسی SOCKS5 پاسخ نامعتبر داد")
        if resp[1] == 0x02:
            raise NetError("این پروکسی نام کاربری/رمز می‌خواهد که پشتیبانی نشده")
        if resp[1] != 0x00:
            raise NetError(f"پروکسی SOCKS5 احراز هویت را رد کرد (کد {resp[1]})")

        # مرحله ۲: درخواست اتصال به مقصد
        host_b = dest_host.encode("idna") if not _is_ip(dest_host) else None
        if host_b:
            req = b"\x05\x01\x00\x03" + struct.pack("!B", len(host_b)) + host_b
        else:
            req = b"\x05\x01\x00\x01" + socket.inet_aton(dest_host)
        req += struct.pack("!H", dest_port)
        self.sendall(req)

        resp = self._recv_exact(4)
        if resp[1] != 0x00:
            codes = {
                1: "خطای عمومی پروکسی", 2: "اتصال توسط قوانین پروکسی رد شد",
                3: "شبکه در دسترس نیست", 4: "میزبان در دسترس نیست",
                5: "اتصال رد شد", 6: "زمان انتظار تمام شد",
                7: "دستور پشتیبانی نمی‌شود", 8: "نوع آدرس پشتیبانی نمی‌شود",
            }
            raise NetError(f"SOCKS5: {codes.get(resp[1], 'کد ' + str(resp[1]))}")

        atyp = resp[3]
        if atyp == 0x01:
            self._recv_exact(4)
        elif atyp == 0x03:
            ln = self._recv_exact(1)[0]
            self._recv_exact(ln)
        elif atyp == 0x04:
            self._recv_exact(16)
        self._recv_exact(2)

    def _recv_exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.recv(n - len(buf))
            if not chunk:
                raise NetError("اتصال پروکسی بسته شد")
            buf += chunk
        return buf


def _is_ip(host: str) -> bool:
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


# ----------------------------------------------------------------------------
# کلاینت HTTP
# ----------------------------------------------------------------------------


class HttpClient:
    """
    کلاینت کوچک HTTP با پشتیبانی از پروکسی، تلاش دوباره و مهلت زمانی.

    proxy: مثل  "http://127.0.0.1:8080"  یا  "socks5://127.0.0.1:1080"
           یا خالی برای اتصال مستقیم.
    """

    def __init__(self, proxy: str = "", timeout: int = 30, retries: int = 3,
                 user_agent: str = "TradeSignalBot/1.0"):
        self.proxy = (proxy or "").strip()
        self.timeout = timeout
        self.retries = max(1, retries)
        self.user_agent = user_agent
        self._opener = None
        if self.proxy.startswith("http://") or self.proxy.startswith("https://"):
            handler = urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
            self._opener = urllib.request.build_opener(handler)

    # ---------------------------------------------------------------- عمومی
    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None,
                 headers: Optional[Dict[str, str]] = None) -> Any:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        body = self._request(url, headers=headers)
        try:
            return json.loads(body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise NetError(f"پاسخ JSON نامعتبر بود: {e} (ابتدا: {body[:160]!r})")

    def get_text(self, url: str, params: Optional[Dict[str, Any]] = None,
                 headers: Optional[Dict[str, str]] = None) -> str:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return self._request(url, headers=headers).decode("utf-8", "replace")

    # ---------------------------------------------------------------- داخلی
    def _request(self, url: str, headers: Optional[Dict[str, str]] = None) -> bytes:
        hdrs = {"User-Agent": self.user_agent, "Accept": "application/json, text/plain, */*"}
        if headers:
            hdrs.update(headers)

        host, port, path, scheme = _split_url(url)
        last: Optional[Exception] = None

        for attempt in range(self.retries):
            try:
                if self.proxy.startswith("socks5://"):
                    raw = self._via_socks5(host, port, hdrs, path)
                else:
                    req = urllib.request.Request(url, headers=hdrs)
                    opener = self._opener or urllib.request.build_opener()
                    with opener.open(req, timeout=self.timeout) as resp:
                        raw = resp.read()
                return raw
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = e.read()[:400].decode("utf-8", "replace")
                except Exception:
                    pass

                # برخی APIها خطای منطقی را با کد HTTP غیر ۲۰۰ برمی‌گردانند
                # و پیام واقعی داخل بدنه است (مثل کاوه‌نگار با کد ۴۱۲).
                # در این حالت، پیام خود سرویس را بالا می‌دهیم نه «خطای شبکه».
                api_msg, api_status = _extract_api_error(detail)
                if api_msg:
                    # خطای منطقی سرویس: تلاش دوباره فایده ندارد
                    raise PermanentError(
                        f"{api_msg}"
                        + (f" (کد {api_status})" if api_status else "")
                    )

                if e.code in (400, 401, 403, 404):
                    raise PermanentError(f"HTTP {e.code} برای {url} — {detail}")
                if e.code == 429:
                    # محدودیت نرخ تلگرام
                    retry_after = 3
                    try:
                        j = json.loads(detail)
                        retry_after = int(j.get("parameters", {}).get("retry_after", 3))
                    except Exception:
                        pass
                    if attempt == self.retries - 1:
                        raise NetError(f"محدودیت نرخ (۴۲۹). بعد از {retry_after} ثانیه دوباره تلاش کنید")
                    time.sleep(retry_after)
                    continue
                last = NetError(f"HTTP {e.code}: {detail or e.reason}")
            except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, NetError) as e:
                last = e
            if attempt < self.retries - 1:
                time.sleep(1.0 * (2 ** attempt))
        raise NetError(f"درخواست به {host} ناموفق بود پس از {self.retries} تلاش: {last}")

    def _via_socks5(self, host: str, port: int, hdrs: Dict[str, str], path: str) -> bytes:
        proxy = self.proxy[len("socks5://"):]
        if "@" in proxy:
            raise NetError("پروکسی SOCKS5 با نام کاربری پشتیبانی نمی‌شود")
        ph, _, pp = proxy.partition(":")
        pport = int(pp or 1080)

        sock = Socks5Connection(ph, pport, host, port, self.timeout)

        ctx = ssl.create_default_context()
        tls = ctx.wrap_socket(sock, server_hostname=host)

        req_lines = [f"GET {path} HTTP/1.1", f"Host: {host}"]
        for k, v in hdrs.items():
            req_lines.append(f"{k}: {v}")
        req_lines.append("Connection: close")
        payload = ("\r\n".join(req_lines) + "\r\n\r\n").encode("utf-8")
        tls.sendall(payload)

        chunks = []
        while True:
            try:
                b = tls.recv(65536)
            except (socket.timeout, ssl.SSLError, OSError):
                break
            if not b:
                break
            chunks.append(b)
        try:
            tls.close()
        except Exception:
            pass

        data = b"".join(chunks)
        head, _, body = data.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        try:
            code = int(status_line.split()[1])
        except (IndexError, ValueError):
            raise NetError(f"پاسخ نامعتبر از پروکسی: {status_line!r}")
        if code >= 400:
            raise PermanentError(f"HTTP {code} (از طریق SOCKS5): {body[:200]!r}")
        return body


def _split_url(url: str):
    p = urllib.parse.urlsplit(url)
    scheme = p.scheme or "https"
    host = p.hostname or ""
    port = p.port or (443 if scheme == "https" else 80)
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return host, port, path, scheme


def _extract_api_error(body: str):
    """
    پیام خطای داخل بدنه‌ی پاسخ را بیرون می‌کشد.

    چرا لازم است؟ بعضی سرویس‌ها (مثل کاوه‌نگار) خطای منطقی را با کد
    HTTP غیر ۲۰۰ برمی‌گردانند و متن واقعی داخل JSON است:
        {"return": {"status": 412, "message": "ارسال کننده نامعتبر است"}}
    بدون این تابع، کاربر پیام «خطای شبکه» می‌دید که گمراه‌کننده است.
    """
    if not body:
        return None, None
    s = body.strip()
    if not s.startswith("{"):
        return None, None
    try:
        data = json.loads(s)
    except (ValueError, TypeError):
        return None, None
    if not isinstance(data, dict):
        return None, None

    # قالب کاوه‌نگار و مشابهش
    ret = data.get("return")
    if isinstance(ret, dict):
        msg = ret.get("message")
        if isinstance(msg, str) and msg.strip():
            status = ret.get("status")
            try:
                status = int(status) if status is not None else None
            except (TypeError, ValueError):
                status = None
            return msg.strip(), status

    # قالب تلگرام و مشابهش
    desc = data.get("description") or data.get("error")
    if isinstance(desc, str) and desc.strip():
        return desc.strip(), data.get("error_code")

    return None, None
