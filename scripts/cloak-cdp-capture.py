#!/usr/bin/env python3
"""
cloak-cdp-capture.py - attach to a RUNNING CloakBrowser CDP endpoint.

Dumps tabs, all cookies, and a screenshot of the main page within seconds.
Zero dependencies (raw-socket WebSocket, stdlib only).

Usage:
    python cloak-cdp-capture.py <cdp-port> [--shot <out.png>] [--tab-url <substr>]

Outputs (all under the user home directory by default, overridable via env):
    .cloak-x-tabs.json      target list
    .cloak-x-cookies.json   all cookies (Network.getAllCookies)
    .cloak-x-shot.png       screenshot of the chosen page
"""
import argparse, base64, json, os, socket, struct, sys, urllib.request


# ---------- minimal RFC6455 client ----------
def ws_connect(host, port, path):
    s = socket.create_connection((host, port), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    req = ("GET %s HTTP/1.1\r\n" % path +
           "Host: %s:%d\r\n" % (host, port) +
           "Upgrade: websocket\r\n"
           "Connection: Upgrade\r\n"
           "Sec-WebSocket-Key: %s\r\n" % key +
           "Sec-WebSocket-Version: 13\r\n\r\n")
    s.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            raise RuntimeError("handshake failed")
        buf += chunk
    status = buf.split(b"\r\n")[0].decode(errors="replace")
    if " 101 " not in status:
        raise RuntimeError("ws handshake failed: " + status)
    return s


def _recv_exact(s, n):
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise RuntimeError("socket closed")
        buf += chunk
    return buf


def ws_recv_msg(s):
    """Return (opcode, payload); answers pings automatically."""
    hdr = _recv_exact(s, 2)
    b0, b1 = hdr[0], hdr[1]
    opcode = b0 & 0x0F
    masked = b1 & 0x80
    length = b1 & 0x7F
    if length == 126:
        length = int.from_bytes(_recv_exact(s, 2), "big")
    elif length == 127:
        length = int.from_bytes(_recv_exact(s, 8), "big")
    if opcode == 0xA:  # pong - skip its payload, keep looping
        return ws_recv_msg(s)
    if opcode == 0x9:  # ping - answer with pong
        payload = _recv_exact(s, length) if length else b""
        _pong(s, payload)
        return ws_recv_msg(s)
    payload = _recv_exact(s, length) if length else b""
    if masked:
        mask = _recv_exact(s, 4)
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


def _frame(s, opcode, payload):
    # client -> server frames MUST carry the mask bit (0x80); Chrome closes the socket otherwise
    header = bytearray([0x80 | opcode])
    n = len(payload)
    maskbit = 0x80 if opcode not in (0x8, 0x9) else 0
    if n < 126:
        header.append(maskbit | n)
    elif n < 65536:
        header.append(maskbit | 126); header += struct.pack(">H", n)
    else:
        header.append(maskbit | 127); header += struct.pack(">Q", n)
    if maskbit:
        mask = os.urandom(4)
        header += mask
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    s.sendall(bytes(header) + payload)


def _pong(s, payload):
    _frame(s, 0xA, payload)


def ws_send(s, obj):
    _frame(s, 0x1, json.dumps(obj).encode())


def cdp_call(s, mid, method, params=None):
    ws_send(s, {"id": mid, "method": method, "params": params or {}})
    while True:
        op, payload = ws_recv_msg(s)
        if op == 0x1:
            msg = json.loads(payload)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("CDP error %s: %s" % (method, msg["error"]))
                return msg.get("result", {})


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port", nargs="?", default=None,
                    help="CDP 端口；省略时从 --port-file 读（默认 ~/.cloak-x-port.txt）")
    ap.add_argument("--port-file", default=None,
                    help="端口文件路径（默认 ~/.cloak-x-port.txt，由 cloak-launch-detached.py 写入）")
    ap.add_argument("--shot", default=os.path.expanduser(r"~\.cloak-x-shot.png"))
    ap.add_argument("--tabs", default=os.path.expanduser(r"~\.cloak-x-tabs.json"))
    ap.add_argument("--cookies", default=os.path.expanduser(r"~\.cloak-x-cookies.json"))
    ap.add_argument("--tab-url", default="x.com", help="pick page target whose url contains this")
    ap.add_argument("--full-page", action="store_true")
    a = ap.parse_args()
    if a.port is not None:
        port = int(a.port)
    else:
        pf = a.port_file or os.path.expanduser("~/.cloak-x-port.txt")
        try:
            port = int(open(pf).read().strip())
        except Exception as e:
            sys.exit("[cloak-cdp-capture] 读不到端口（%s）: %s — 先跑 cloak-launch-detached.py" % (pf, e))

    # liveness + browser ws endpoint
    ver = json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d/json/version" % port, timeout=5).read().decode())
    browser_ws = ver["webSocketDebuggerUrl"]
    path = browser_ws.split("//", 1)[1]
    host, _, wspath = path.partition("/")
    bpath = "/" + wspath

    s = ws_connect(host.split(":")[0], int(port), bpath)
    targets = cdp_call(s, 1, "Target.getTargets")
    with open(a.tabs, "w") as f:
        json.dump(targets, f, indent=2)
    pages = [t for t in targets["targetTypes" if "targetTypes" in targets else "targetInfos"]
             if t.get("type") == "page"]
    chosen = None
    for p in pages:
        if a.tab_url in p.get("url", ""):
            chosen = p
            break
    chosen = chosen or (pages[0] if pages else None)
    # Target.getTargets has no webSocketDebuggerUrl; map targetId -> page ws via /json/list
    if chosen and not chosen.get("webSocketDebuggerUrl"):
        try:
            lst = json.loads(urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % port, timeout=5).read().decode())
            for item in lst:
                if item.get("id") == chosen.get("targetId"):
                    chosen["webSocketDebuggerUrl"] = item.get("webSocketDebuggerUrl")
                    break
        except Exception:
            pass

    # Storage.getCookies works on the browser-level target (Network.* is page-only)
    cookies = cdp_call(s, 2, "Storage.getCookies").get("cookies", [])
    with open(a.cookies, "w") as f:
        json.dump(cookies, f, indent=2)

    shot_info = None
    if chosen and chosen.get("webSocketDebuggerUrl"):
        pp = chosen["webSocketDebuggerUrl"].split("//", 1)[1]
        ppath = "/" + pp.partition("/")[2]
        ps = ws_connect(host.split(":")[0], int(port), ppath)
        cdp_call(ps, 1, "Page.enable")
        cdp_call(ps, 2, "Runtime.enable")
        url_title = cdp_call(ps, 3, "Runtime.evaluate",
                             {"expression": "JSON.stringify({url: location.href, title: document.title})",
                              "returnByValue": True})["result"]["value"]
        shot = cdp_call(ps, 4, "Page.captureScreenshot",
                        {"format": "png", "captureBeyondViewport": a.full_page})
        with open(a.shot, "wb") as f:
            f.write(base64.b64decode(shot["data"]))
        shot_info = {"page": chosen, "doc": json.loads(url_title),
                     "shot": a.shot, "bytes": os.path.getsize(a.shot)}
        try:
            _frame(ps, 0x8, b"")
        except Exception:
            pass

    print("[cloak-cdp-capture] port=%d" % port)
    print("[cloak-cdp-capture] tabs=%d cookies=%d" % (len(pages), len(cookies)))
    if shot_info:
        print("[cloak-cdp-capture] shot=%s (%d bytes)" % (a.shot, shot_info["bytes"]))
        print("[cloak-cdp-capture] page:", json.dumps(shot_info["doc"]))
    else:
        print("[cloak-cdp-capture] no page target; tabs only")


if __name__ == "__main__":
    main()
