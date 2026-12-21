#!/usr/bin/env python3
"""PC prototype of the ESP wake listener: connect to Signal as linked device 'esp-wake', print the unencrypted envelope
metadata of everything that arrives, ack it. Same protocol the ESP32 firmware uses (raw websocket, minimal protobuf).
Usage: python3 proto.py [seconds]   (credentials from ~/esp-wake/device/data, never printed)
"""
import base64, json, os, socket, ssl, struct, sys, time

BASE = os.path.expanduser("~/esp-wake")
cred = dict(l.split("=", 1) for l in open(f"{BASE}/device.env").read().splitlines() if "=" in l)
ACI, DEVICE, PASSWORD = cred["SIGNAL_ACI"], int(cred["SIGNAL_DEVICE_ID"]), cred["SIGNAL_DEVICE_PASSWORD"]
HOST = "chat.signal.org"
import uuid as _u
OWN = _u.UUID(ACI).bytes


def varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1
        r |= (c & 0x7F) << s; s += 7
        if c < 0x80:
            return r, i


def fields(b):
    i, out = 0, []
    while i < len(b):
        key, i = varint(b, i)
        f, wt = key >> 3, key & 7
        if wt == 0:
            v, i = varint(b, i)
        elif wt == 2:
            n, i = varint(b, i); v = b[i:i + n]; i += n
        elif wt == 1:
            v = b[i:i + 8]; i += 8
        elif wt == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise ValueError(f"wire type {wt}")
        out.append((f, v))
    return out


def enc_varint(n):
    out = b""
    while True:
        c = n & 0x7F; n >>= 7
        out += bytes([c | (0x80 if n else 0)])
        if not n:
            return out


def fld(f, v):
    if isinstance(v, int):
        return enc_varint(f << 3) + enc_varint(v)
    return enc_varint(f << 3 | 2) + enc_varint(len(v)) + v


def ws_send(s, payload):
    mask = os.urandom(4)
    n = len(payload)
    hdr = b"\x82" + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
    s.sendall(hdr + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))


def recv_exact(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise ConnectionError("closed")
        b += c
    return b


def ws_recv(s):
    h = recv_exact(s, 2)
    op, n = h[0] & 0x0F, h[1] & 0x7F
    if n == 126:
        n = struct.unpack(">H", recv_exact(s, 2))[0]
    elif n == 127:
        n = struct.unpack(">Q", recv_exact(s, 8))[0]
    if h[1] & 0x80:
        recv_exact(s, 4)
    return op, recv_exact(s, n)


def main():
    dur = float(sys.argv[1]) if len(sys.argv) > 1 else 120
    ctx = ssl.create_default_context(cafile=f"{BASE}/signal-ca.pem")
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    s = ctx.wrap_socket(socket.create_connection((HOST, 443), timeout=10), server_hostname=HOST)
    auth = base64.b64encode(f"{ACI}.{DEVICE}:{PASSWORD}".encode()).decode()
    req = (f"GET /v1/websocket/ HTTP/1.1\r\nHost: {HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n"
           f"Authorization: Basic {auth}\r\nX-Signal-Agent: esp-wake\r\n\r\n")
    s.sendall(req.encode())
    head = b""
    while b"\r\n\r\n" not in head:
        head += s.recv(1)
    print(time.strftime("%T"), "handshake:", head.split(b"\r\n")[0].decode(), "| TLS", s.version(), s.cipher()[0])
    if b" 101 " not in head.split(b"\r\n")[0]:
        return
    s.settimeout(1)
    t0 = last_ka = time.time()
    kid = 1
    while time.time() - t0 < dur:
        if time.time() - last_ka > 30:
            ws_send(s, fld(1, 1) + fld(2, fld(1, b"GET") + fld(2, b"/v1/keepalive") + fld(4, kid))); kid += 1
            last_ka = time.time()
        try:
            op, data = ws_recv(s)
        except socket.timeout:
            continue
        if op == 8:
            print("server closed", data[:2].hex(), data[2:]); return
        if op != 2:
            continue
        msg = dict(fields(data))
        if msg.get(1) == 2:
            r = dict(fields(msg[3])); print(time.strftime("%T"), "response id", r.get(1), "status", r.get(2)); continue
        r = fields(msg[2])
        rd = dict(r)
        path, rid = rd.get(2, b"").decode(), rd.get(4)
        info = ""
        if path == "/api/v1/message":
            e = fields(rd.get(3, b""))
            ed = dict(e)
            info = (f"type={ed.get(1)} urgent={ed.get(14, 'unset(=true)')} ephemeral={ed.get(12, 0)} story={ed.get(16, 0)} "
                    f"src={'OWN' if ed.get(19) == OWN or ed.get(11, b'').decode(errors='replace') == ACI else ('sealed' if 19 not in ed and 11 not in ed else 'other')} "
                    f"srcdev={ed.get(7)} content={len(ed.get(8, b''))}B fields={sorted(set(f for f, _ in e))}")
        print(time.strftime("%T"), rd.get(1, b"").decode(), path, info)
        ws_send(s, fld(1, 2) + fld(3, fld(1, rid) + fld(2, 200) + fld(3, b"OK")))


main()
