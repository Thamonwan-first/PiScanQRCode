"""Tests for pure-stdlib Chrome DevTools Protocol (CDP) WebSocket typer and Escape handling."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading

from piscan.actions.cdp_typer import CdpPageTyper
from piscan.config import WebConfig


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError
        buf.extend(chunk)
    return bytes(buf)


def _send_unmasked_text(conn: socket.socket, text: str) -> None:
    data = text.encode("utf-8")
    header = bytearray([0x81])
    if len(data) < 126:
        header.append(len(data))
    else:
        header.append(126)
        header.extend(struct.pack("!H", len(data)))
    conn.sendall(bytes(header) + data)


def _recv_masked_text(conn: socket.socket) -> tuple[int, str]:
    b1, b2 = _recv_exact(conn, 2)
    opcode = b1 & 0x0F
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(conn, 8))[0]
    mask = _recv_exact(conn, 4) if (b2 & 0x80) else b""
    payload = _recv_exact(conn, length)
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload.decode("utf-8", errors="replace")


def test_cdp_page_typer_end_to_end() -> None:
    received_cdp: list[dict] = []
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def serve() -> None:
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            with conn:
                req = bytearray()
                while b"\r\n\r\n" not in req:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    req.extend(chunk)
                req_text = req.decode("ascii", errors="ignore")
                if req_text.startswith("GET /json/list "):
                    targets = [
                        {
                            "type": "page",
                            "url": "https://webapp.slri.or.th/newyear2027/Administrator/star-check",
                            "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/1",
                        }
                    ]
                    body = json.dumps(targets).encode("utf-8")
                    conn.sendall(
                        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode("ascii")
                        + body
                    )
                elif "Upgrade: websocket" in req_text:
                    key = ""
                    for line in req_text.splitlines():
                        if line.lower().startswith("sec-websocket-key:"):
                            key = line.split(":", 1)[1].strip()
                    accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
                    conn.sendall(
                        f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
                    )
                    while not stop.is_set():
                        try:
                            opcode, msg_txt = _recv_masked_text(conn)
                        except EOFError:
                            break
                        if opcode == 0x8:
                            break
                        cmd = json.loads(msg_txt)
                        received_cdp.append(cmd)
                        res = {"result": {"value": True}} if cmd["method"] == "Runtime.evaluate" else {}
                        _send_unmasked_text(conn, json.dumps({"id": cmd["id"], "result": res}))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        cdp = CdpPageTyper(WebConfig(cdp_port=port))
        assert cdp.type_payload("SLRI.BADGE.001", press_enter=True, esc_before_type=True) is True
        methods = [c["method"] for c in received_cdp]
        # Esc (down+up) -> Runtime.evaluate (focus) -> Input.insertText -> Enter (down+up)
        assert methods == [
            "Input.dispatchKeyEvent",
            "Input.dispatchKeyEvent",
            "Runtime.evaluate",
            "Input.insertText",
            "Input.dispatchKeyEvent",
            "Input.dispatchKeyEvent",
        ]
        assert received_cdp[0]["params"]["key"] == "Escape"
        assert "inputmode" in received_cdp[2]["params"]["expression"]
        assert "__piscanPopupWatch" in received_cdp[2]["params"]["expression"]
        assert received_cdp[3]["params"]["text"] == "SLRI.BADGE.001"
        assert received_cdp[4]["params"]["key"] == "Enter"

        received_cdp.clear()
        assert cdp.send_escape() is True
        assert [c["method"] for c in received_cdp] == [
            "Input.dispatchKeyEvent",
            "Input.dispatchKeyEvent",
        ]

        received_cdp.clear()
        assert cdp.send_escape(refocus_input=True) is True
        assert [c["method"] for c in received_cdp] == [
            "Input.dispatchKeyEvent",
            "Input.dispatchKeyEvent",
            "Runtime.evaluate",
        ]
    finally:
        stop.set()
        thread.join(timeout=2.0)
        srv.close()


def test_cdp_wait_until_popup_closed_and_cancel() -> None:
    poll_count = 0
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def serve() -> None:
        nonlocal poll_count
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            with conn:
                req = bytearray()
                while b"\r\n\r\n" not in req:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    req.extend(chunk)
                req_text = req.decode("ascii", errors="ignore")
                if req_text.startswith("GET /json/list "):
                    targets = [
                        {
                            "type": "page",
                            "url": "https://webapp.slri.or.th/newyear2027/Administrator/star-check",
                            "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/1",
                        }
                    ]
                    body = json.dumps(targets).encode("utf-8")
                    conn.sendall(
                        f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode("ascii")
                        + body
                    )
                elif "Upgrade: websocket" in req_text:
                    key = ""
                    for line in req_text.splitlines():
                        if line.lower().startswith("sec-websocket-key:"):
                            key = line.split(":", 1)[1].strip()
                    accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
                    conn.sendall(
                        f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
                    )
                    while not stop.is_set():
                        try:
                            opcode, msg_txt = _recv_masked_text(conn)
                        except EOFError:
                            break
                        if opcode == 0x8:
                            break
                        cmd = json.loads(msg_txt)
                        poll_count += 1
                        closed = poll_count >= 3
                        _send_unmasked_text(
                            conn,
                            json.dumps(
                                {
                                    "id": cmd["id"],
                                    "result": {"result": {"value": {"closed": closed, "reason": "modal-closed" if closed else "waiting"}}},
                                }
                            ),
                        )

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        cdp = CdpPageTyper(WebConfig(cdp_port=port))
        cancel = threading.Event()
        assert cdp.wait_until_popup_closed(cancel, poll_interval=0.01) is True
        assert poll_count == 3

        cancel.set()
        assert cdp.wait_until_popup_closed(cancel, poll_interval=0.01) is False
    finally:
        stop.set()
        thread.join(timeout=2.0)
        srv.close()
