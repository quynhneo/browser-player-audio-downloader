"""Pure-stdlib Chrome DevTools Protocol (CDP) WebSocket client & browser helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import struct
from typing import Any
import urllib.parse
import urllib.request

GENERIC_INSPECT_TAB_JS = r"""
(() => {
  const AUDIO_EXT_RE = /\.(mp3|m4a|wav|ogg|opus|flac|aac|webm|m3u8)(\?|$)/i;

  const mediaSessionTitle =
    (navigator.mediaSession &&
      navigator.mediaSession.metadata &&
      navigator.mediaSession.metadata.title) ||
    null;

  const dialog = document.querySelector('[role="dialog"][aria-label]');
  const dialogLabel = dialog ? dialog.getAttribute('aria-label') : null;

  const mediaEls = Array.from(document.querySelectorAll('audio, video'));
  const domMedia = mediaEls.map((el, idx) => {
    const src = el.currentSrc || el.src || '';
    return {
      index: idx,
      tagName: el.tagName.toLowerCase(),
      src,
      className: el.className || '',
      paused: Boolean(el.paused),
      loop: Boolean(el.loop),
      autoplay: Boolean(el.hasAttribute('autoplay')),
      volume: Number(el.volume),
      currentTime: Number.isFinite(el.currentTime) ? Math.round(el.currentTime * 10) / 10 : 0,
      duration: Number.isFinite(el.duration) ? Math.round(el.duration * 10) / 10 : null,
    };
  });

  const hookMedia = Array.isArray(window.__BROWSER_AUDIO_HISTORY__)
    ? window.__BROWSER_AUDIO_HISTORY__
    : [];

  const resourceEntries = performance
    .getEntriesByType('resource')
    .filter((e) => {
      const it = (e.initiatorType || '').toLowerCase();
      return (
        it === 'audio' ||
        it === 'video' ||
        it === 'media' ||
        AUDIO_EXT_RE.test(e.name || '')
      );
    })
    .map((e) => e.name);

  return {
    pageUrl: location.href,
    pageTitle: document.title,
    mediaSessionTitle,
    dialogLabel,
    domMedia,
    hookMedia,
    recentMediaResources: Array.from(new Set(resourceEntries)),
  };
})()
"""


class CDPConnectionError(RuntimeError):
    """Raised when Chrome DevTools Protocol connection or command fails."""


class MinimalWebSocket:
    """Minimal RFC 6455 WebSocket client over stdlib `socket` for local CDP."""

    def __init__(self, ws_url: str, connect_timeout: float = 65.0) -> None:
        parsed = urllib.parse.urlparse(ws_url)
        if parsed.scheme not in ("ws",):
            raise CDPConnectionError(f"Unsupported WebSocket URL scheme: {ws_url}")
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        self.path = path
        self._sock = socket.create_connection((self.host, self.port), timeout=connect_timeout)
        self._buf = bytearray()
        self._handshake()

    def _handshake(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).encode("ascii")
        self._sock.sendall(req)

        header_end = -1
        while header_end == -1:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise CDPConnectionError(
                    "Chrome closed the debugging connection (click 'Allow' in Chrome if prompted)."
                )
            self._buf.extend(chunk)
            header_end = self._buf.find(b"\r\n\r\n")

        header_bytes = bytes(self._buf[:header_end])
        del self._buf[: header_end + 4]
        status_line = header_bytes.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
        if " 101 " not in status_line:
            raise CDPConnectionError(f"WebSocket upgrade rejected by Chrome: {status_line}")

        expected_accept = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected_accept.lower().encode("ascii") not in header_bytes.lower():
            raise CDPConnectionError("Invalid Sec-WebSocket-Accept header during CDP handshake.")

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise CDPConnectionError("CDP WebSocket connection closed unexpectedly.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        length = len(payload)
        header = bytearray([0x81])  # FIN=1, text frame
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))

        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(header + masked)

    def recv_text(self, timeout: float = 30.0) -> str:
        self._sock.settimeout(timeout)
        fragments: list[bytes] = []
        while True:
            b0, b1 = self._read_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read_exact(8))
            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(length)
            if masked:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                raise CDPConnectionError("Chrome closed the CDP WebSocket session.")
            if opcode == 0x9:  # Ping -> Pong
                self._send_control(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x0, 0x1, 0x2):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")

    def _send_control(self, opcode: int, payload: bytes = b"") -> None:
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload[:125]))
        frame = bytes([0x80 | opcode, 0x80 | len(masked)]) + mask + masked
        self._sock.sendall(frame)

    def close(self) -> None:
        try:
            self._send_control(0x8)
        except Exception:
            pass
        try:
            self._sock.close()
        except Exception:
            pass


class CDPClient:
    """Thin synchronous JSON-RPC client over `MinimalWebSocket` for Chrome CDP."""

    def __init__(self, ws_url: str) -> None:
        self.ws = MinimalWebSocket(ws_url)
        self._next_id = 1

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        msg_id = self._next_id
        self._next_id += 1
        req: dict[str, Any] = {"id": msg_id, "method": method, "params": params or {}}
        if session_id:
            req["sessionId"] = session_id
        self.ws.send_text(json.dumps(req))

        while True:
            raw = self.ws.recv_text(timeout=timeout)
            msg = json.loads(raw)
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise CDPConnectionError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result") or {}

    def close(self) -> None:
        self.ws.close()


def default_devtools_port_files() -> list[Path]:
    home = Path.home()
    system = platform.system()
    candidates: list[Path] = []
    if system == "Darwin":
        base = home / "Library" / "Application Support" / "Google"
        for chan in ("Chrome", "Chrome Canary", "Chrome Beta"):
            candidates.append(base / chan / "DevToolsActivePort")
    elif system == "Windows":
        local = Path(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")))
        candidates.append(local / "Google" / "Chrome" / "User Data" / "DevToolsActivePort")
    else:
        cfg = home / ".config"
        for chan in ("google-chrome", "google-chrome-beta", "chromium"):
            candidates.append(cfg / chan / "DevToolsActivePort")
    return candidates


def resolve_chrome_ws_url(
    ws_url: str | None = None,
    port: int | None = None,
    profile_dir: str | None = None,
) -> str:
    if ws_url:
        return ws_url

    if port:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5.0) as r:
                info = json.loads(r.read().decode("utf-8"))
                if info.get("webSocketDebuggerUrl"):
                    return info["webSocketDebuggerUrl"]
        except Exception:
            pass

    port_files = (
        [Path(profile_dir).expanduser() / "DevToolsActivePort"]
        if profile_dir
        else default_devtools_port_files()
    )
    for pf in port_files:
        if pf.is_file():
            lines = [ln.strip() for ln in pf.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if len(lines) >= 2 and lines[0].isdigit():
                p = int(lines[0])
                ws_path = lines[1] if lines[1].startswith("/") else f"/{lines[1]}"
                return f"ws://127.0.0.1:{p}{ws_path}"

    checked = ", ".join(str(p) for p in port_files)
    raise CDPConnectionError(
        "Could not find Chrome's DevToolsActivePort file.\n"
        "Make sure Google Chrome is open and remote debugging is enabled at:\n"
        "  chrome://inspect/#remote-debugging\n"
        f"(Checked: {checked})"
    )


def inspect_browser_tabs(
    cdp: CDPClient,
    url_filter: str = "",
    inspect_js: str = GENERIC_INSPECT_TAB_JS,
) -> list[dict[str, Any]]:
    """Inspect open Chrome page targets matching `url_filter` and return evaluated media state."""
    targets_res = cdp.call("Target.getTargets")
    target_infos = targets_res.get("targetInfos") or []
    needle = url_filter.lower().strip()

    matched_pages = []
    for t in target_infos:
        if t.get("type") != "page":
            continue
        url = t.get("url") or ""
        if url.startswith(("chrome://", "devtools://", "chrome-extension://", "about:")):
            continue
        if needle and needle not in url.lower():
            continue
        matched_pages.append(t)

    results: list[dict[str, Any]] = []
    for target in matched_pages:
        target_id = target["targetId"]
        attach = cdp.call(
            "Target.attachToTarget",
            {"targetId": target_id, "flatten": True},
        )
        session_id = attach["sessionId"]
        try:
            eval_res = cdp.call(
                "Runtime.evaluate",
                {"expression": inspect_js, "returnByValue": True},
                session_id=session_id,
            )
            val = ((eval_res.get("result") or {}).get("value")) or {}
            val["targetId"] = target_id
            results.append(val)
        finally:
            try:
                cdp.call("Target.detachFromTarget", {"sessionId": session_id})
            except Exception:
                pass
    return results


def extract_cookie_from_chrome(
    domain_substring: str,
    cookie_name: str,
    ws_url: str | None = None,
    port: int | None = None,
    profile_dir: str | None = None,
) -> str:
    """Read a cookie value for `domain_substring` from running Chrome via CDP."""
    resolved_ws = resolve_chrome_ws_url(ws_url, port, profile_dir)
    cdp = CDPClient(resolved_ws)
    domain_needle = domain_substring.lower()
    try:
        try:
            res = cdp.call("Storage.getCookies")
            for c in res.get("cookies") or []:
                if c.get("name") == cookie_name and domain_needle in (c.get("domain") or "").lower():
                    val = (c.get("value") or "").strip()
                    if val:
                        return urllib.parse.unquote(val)
        except Exception:
            pass

        targets = (cdp.call("Target.getTargets").get("targetInfos")) or []
        js_expr = (
            f"(document.cookie.split('; ').find(r => r.startsWith({json.dumps(cookie_name + '=')})) || '')"
            ".split('=').slice(1).join('=')"
        )
        for t in targets:
            if t.get("type") == "page" and domain_needle in (t.get("url") or "").lower():
                attach = cdp.call(
                    "Target.attachToTarget",
                    {"targetId": t["targetId"], "flatten": True},
                )
                sid = attach["sessionId"]
                try:
                    ev = cdp.call(
                        "Runtime.evaluate",
                        {"expression": js_expr, "returnByValue": True},
                        session_id=sid,
                    )
                    token = (((ev.get("result") or {}).get("value")) or "").strip()
                    if token:
                        return urllib.parse.unquote(token)
                finally:
                    try:
                        cdp.call("Target.detachFromTarget", {"sessionId": sid})
                    except Exception:
                        pass
    finally:
        cdp.close()

    raise CDPConnectionError(
        f"Could not find cookie '{cookie_name}' for '{domain_substring}' in Chrome."
    )
