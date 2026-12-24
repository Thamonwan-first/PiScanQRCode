"""Pure-stdlib Chrome DevTools Protocol (CDP) helper for hands-free web input focus & typing."""

from __future__ import annotations

import base64
import json
import logging
import os
import socket
import struct
import threading
import time
from typing import Any
from urllib.parse import urlparse
from urllib.request import urlopen

from piscan.config import WebConfig

logger = logging.getLogger(__name__)


def _read_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("WebSocket closed unexpectedly")
        buf.extend(chunk)
    return bytes(buf)


def _send_ws_frame(sock: socket.socket, opcode: int, data: bytes) -> None:
    """Send a masked RFC 6455 WebSocket frame from client to server."""
    header = bytearray([0x80 | opcode])
    length = len(data)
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
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    sock.sendall(bytes(header) + masked)


def _recv_ws_text(sock: socket.socket) -> str:
    """Read next text frame from server, responding to pings automatically."""
    while True:
        b1, b2 = _read_exact(sock, 2)
        opcode = b1 & 0x0F
        is_masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", _read_exact(sock, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _read_exact(sock, 8))[0]

        mask = _read_exact(sock, 4) if is_masked else b""
        payload = _read_exact(sock, length)
        if is_masked:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

        if opcode == 0x8:
            raise ConnectionError("WebSocket closed by Chromium")
        if opcode == 0x9:
            _send_ws_frame(sock, 0xA, payload)
            continue
        if opcode == 0x1:
            return payload.decode("utf-8")


class _CdpSession:
    """Short-lived synchronous CDP WebSocket session."""

    def __init__(self, ws_url: str, timeout: float = 2.0) -> None:
        parsed = urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 9222
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        self._msg_id = 0
        self._handshake(host, port, path)

    def _handshake(self, host: str, port: int, path: str) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        resp = bytearray()
        while b"\r\n\r\n" not in resp:
            chunk = self._sock.recv(1024)
            if not chunk:
                raise ConnectionError("CDP handshake failed")
            resp.extend(chunk)
        status_line = resp.split(b"\r\n", 1)[0]
        if b"101" not in status_line:
            raise ConnectionError(f"Unexpected CDP handshake status: {status_line!r}")

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        cmd_id = self._msg_id
        body = json.dumps({"id": cmd_id, "method": method, "params": params or {}})
        _send_ws_frame(self._sock, 0x1, body.encode("utf-8"))

        while True:
            raw = _recv_ws_text(self._sock)
            msg = json.loads(raw)
            if msg.get("id") == cmd_id:
                return msg

    def close(self) -> None:
        try:
            _send_ws_frame(self._sock, 0x8, b"")
        except Exception:
            pass
        self._sock.close()

    def __enter__(self) -> _CdpSession:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def _build_focus_js(selector: str, clear_before_type: bool, suppress_virtual_keyboard: bool = True) -> str:
    selector_json = json.dumps(selector.strip())
    clear_flag = "true" if clear_before_type else "false"
    suppress_flag = "true" if suppress_virtual_keyboard else "false"
    return f"""
(() => {{
  const customSel = {selector_json};
  let el = customSel ? document.querySelector(customSel) : null;
  if (!el) {{
    const candidates = [...document.querySelectorAll(
      'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]):not([disabled]), textarea:not([disabled])'
    )];
    el = candidates.find(e => e.offsetParent !== null && !e.readOnly) || candidates[0];
  }}
  if (!el) return false;
  if ({suppress_flag}) el.setAttribute('inputmode', 'none');
  el.focus();
  if ({clear_flag}) {{
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(el, '');
    else el.value = '';
    el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  }}
  const modalSel = 'dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"], .swal2-container, .swal-overlay, .modal.show, .modal.in, [class*="modal"], [class*="popup"], [class*="dialog"]';
  const isVisible = (m) => {{
    if (!m || !m.isConnected) return false;
    const st = window.getComputedStyle(m);
    if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
    const r = m.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }};
  const baseline = new WeakSet([...document.querySelectorAll(modalSel)].filter(isVisible));
  const activeModals = () => [...document.querySelectorAll(modalSel)].filter(m => !baseline.has(m) && isVisible(m));
  window.__piscanPopupWatch = {{
    seq: ((window.__piscanPopupWatch && window.__piscanPopupWatch.seq) || 0) + 1,
    armedAt: Date.now(),
    sawModal: false,
    gonePolls: 0,
    closed: false,
    reason: '',
    activeModals,
  }};
  if (!window.__piscanPopupListenersBound) {{
    window.__piscanPopupListenersBound = true;
    window.addEventListener('keydown', (e) => {{
      const w = window.__piscanPopupWatch;
      if (w && !w.closed && e.isTrusted && e.key === 'Escape') {{
        w.closed = true;
        w.reason = 'escape';
      }}
    }}, true);
    document.addEventListener('click', (e) => {{
      const w = window.__piscanPopupWatch;
      if (!w || w.closed || w.sawModal) return;
      if (!e.isTrusted || e.detail === 0) return;
      if (Date.now() - w.armedAt < 350) return;
      const target = e.target && e.target.closest
        ? e.target.closest('button, [role="button"], input[type="button"], a.btn, [class*="close"], [data-dismiss], [data-bs-dismiss]')
        : null;
      if (target) {{
        setTimeout(() => {{
          if (w === window.__piscanPopupWatch && w.activeModals().length === 0) {{
            w.closed = true;
            w.reason = 'button-click';
          }}
        }}, 80);
      }}
    }}, true);
  }}
  return true;
}})()
"""


def _build_popup_poll_js() -> str:
    return """
(() => {
  const w = window.__piscanPopupWatch;
  if (!w) return { closed: true, reason: 'navigated' };
  if (w.closed) return { closed: true, reason: w.reason || 'event' };
  const openCount = w.activeModals ? w.activeModals().length : 0;
  if (openCount > 0) {
    w.sawModal = true;
    w.gonePolls = 0;
    return { closed: false, reason: 'modal-open' };
  }
  if (w.sawModal) {
    w.gonePolls = (w.gonePolls || 0) + 1;
    if (w.gonePolls >= 2) {
      w.closed = true;
      w.reason = 'modal-closed';
      return { closed: true, reason: 'modal-closed' };
    }
  }
  return { closed: false, reason: 'waiting' };
})()
"""


class CdpPageTyper:
    """Drives Chromium over CDP to close popups (Esc), focus the input box, insert text, and press Enter."""

    def __init__(self, web_config: WebConfig, host: str = "127.0.0.1") -> None:
        self._web = web_config
        self._host = host

    def find_page_ws_url(self) -> str | None:
        if self._web.cdp_port <= 0:
            return None
        url = f"http://{self._host}:{self._web.cdp_port}/json/list"
        try:
            with urlopen(url, timeout=1.0) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None

        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not pages:
            return None
        target_hint = "star-check"
        if self._web.url:
            path_part = urlparse(self._web.url).path.rstrip("/")
            if path_part:
                target_hint = path_part.rsplit("/", 1)[-1] or target_hint
        for page in pages:
            if target_hint in str(page.get("url", "")):
                return str(page["webSocketDebuggerUrl"])
        return str(pages[0]["webSocketDebuggerUrl"])

    def is_available(self) -> bool:
        return self.find_page_ws_url() is not None

    def send_escape(self, refocus_input: bool = False) -> bool:
        ws_url = self.find_page_ws_url()
        if not ws_url:
            return False
        try:
            with _CdpSession(ws_url) as cdp:
                self._dispatch_key(cdp, key="Escape", code="Escape", vk=27)
                if refocus_input:
                    time.sleep(0.08)
                    cdp.call(
                        "Runtime.evaluate",
                        {"expression": _build_focus_js(self._web.input_selector, clear_before_type=False)},
                    )
                return True
        except Exception as exc:
            logger.debug("CDP send_escape failed: %s", exc)
            return False

    def type_payload(self, text: str, press_enter: bool = True, esc_before_type: bool = True) -> bool:
        ws_url = self.find_page_ws_url()
        if not ws_url:
            return False
        try:
            with _CdpSession(ws_url) as cdp:
                if esc_before_type:
                    self._dispatch_key(cdp, key="Escape", code="Escape", vk=27)
                    time.sleep(0.12)

                eval_res = cdp.call(
                    "Runtime.evaluate",
                    {
                        "expression": _build_focus_js(
                            self._web.input_selector,
                            clear_before_type=self._web.clear_before_type,
                        ),
                        "returnByValue": True,
                    },
                )
                focused = bool(eval_res.get("result", {}).get("result", {}).get("value", False))
                if not focused:
                    logger.warning("CDP connected, but no visible text <input> was found on the page.")
                    return False

                cdp.call("Input.insertText", {"text": text})
                if press_enter:
                    self._dispatch_key(cdp, key="Enter", code="Enter", vk=13, text="\r")
                return True
        except Exception as exc:
            logger.warning("CDP type_payload failed: %s", exc)
            return False

    def wait_until_popup_closed(
        self,
        cancel_event: threading.Event,
        poll_interval: float = 0.2,
    ) -> bool:
        """Block until the web result popup closes (click/Esc), cancel_event is set, or CDP disconnects."""
        ws_url = self.find_page_ws_url()
        if not ws_url:
            return False
        poll_js = _build_popup_poll_js()
        try:
            with _CdpSession(ws_url) as cdp:
                while not cancel_event.is_set():
                    res = cdp.call(
                        "Runtime.evaluate",
                        {"expression": poll_js, "returnByValue": True},
                    )
                    if "exceptionDetails" in res.get("result", {}):
                        logger.warning("CDP popup poll JS exception; releasing scan gate.")
                        return False
                    val = res.get("result", {}).get("result", {}).get("value", False)
                    if isinstance(val, dict):
                        closed = bool(val.get("closed", False))
                        reason = str(val.get("reason", "unknown"))
                    else:
                        closed = bool(val)
                        reason = "poll"
                    if closed:
                        logger.info("Web popup wait finished (%s); ready for next scan.", reason)
                        return True
                    cancel_event.wait(poll_interval)
                return False
        except Exception as exc:
            logger.warning("CDP wait_until_popup_closed ended: %s", exc)
            return False

    @staticmethod
    def _dispatch_key(cdp: _CdpSession, key: str, code: str, vk: int, text: str = "") -> None:
        down_params: dict[str, Any] = {
            "type": "keyDown",
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
        if text:
            down_params["text"] = text
            down_params["unmodifiedText"] = text
        cdp.call("Input.dispatchKeyEvent", down_params)
        cdp.call(
            "Input.dispatchKeyEvent",
            {
                "type": "keyUp",
                "key": key,
                "code": code,
                "windowsVirtualKeyCode": vk,
                "nativeVirtualKeyCode": vk,
            },
        )
