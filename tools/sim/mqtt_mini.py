"""MQTT tối giản để thử giao diện khi máy không có mosquitto (chỉ WebSocket 127.0.0.1:9001). Cần: pip install websockets

    python mqtt_mini.py broker
    python mqtt_mini.py pub -t chu/de -m "noi dung" [-r]     (-n: xoá tin giữ lại)
    python mqtt_mini.py sub -t chu/de                        (in một tin rồi thoát, chờ tối đa 6 giây)
"""
import asyncio
import sys

import websockets

subs, retained = [], {}
def pkt(h, body):
    n, out = len(body), bytearray([h])
    while True:
        b, n = n % 128, n // 128
        out.append(b | (128 if n else 0))
        if not n: return bytes(out) + body
def match(f, t):
    a, b = f.split('/'), t.split('/')
    return len(a) == len(b) and all(x in ('+', y) for x, y in zip(a, b))
def publish_msg(topic, payload):
    t = topic.encode(); return pkt(0x30, len(t).to_bytes(2, 'big') + t + payload)
async def handle(ws):
    buf = bytearray()
    try:
        async for data in ws:
            buf += data
            while len(buf) >= 2:
                i, rem, m = 1, 0, 1
                while i < len(buf):
                    b = buf[i]; i += 1; rem += (b & 127) * m; m *= 128
                    if not b & 128: break
                if len(buf) < i + rem: break
                typ, flags, body = buf[0] >> 4, buf[0] & 15, bytes(buf[i:i + rem]); del buf[:i + rem]
                if typ == 1: await ws.send(b'\x20\x02\x00\x00')
                elif typ == 8:
                    n = int.from_bytes(body[2:4], 'big'); f = body[4:4 + n].decode()
                    subs.append((ws, f)); await ws.send(pkt(0x90, body[:2] + b'\x00'))
                    for t, p in retained.items():
                        if match(f, t): await ws.send(publish_msg(t, p))
                elif typ == 3:
                    n = int.from_bytes(body[:2], 'big'); t = body[2:2 + n].decode(); p = body[2 + n:]
                    if flags & 1:
                        if p: retained[t] = p
                        else: retained.pop(t, None)
                    for w, f in list(subs):
                        if match(f, t):
                            try: await w.send(publish_msg(t, p))
                            except Exception: pass
                elif typ == 12: await ws.send(b'\xd0\x00')
    finally:
        subs[:] = [s for s in subs if s[0] is not ws]
async def broker():
    async with websockets.serve(handle, '127.0.0.1', 9001, subprotocols=['mqtt']):
        await asyncio.Future()

def s(x): return len(x.encode()).to_bytes(2, 'big') + x.encode()
async def client(a):
    mode, topic = a[0], a[a.index('-t') + 1]
    async with websockets.connect('ws://127.0.0.1:9001', subprotocols=['mqtt']) as w:
        await w.send(pkt(0x10, s('MQTT') + bytes([4, 2, 0, 30]) + s('t' + mode))); await w.recv()
        if mode == 'pub':
            if '-f' in a:                       # nội dung nhị phân lấy từ file (như mosquitto_pub -f)
                with open(a[a.index('-f') + 1], 'rb') as fh: m = fh.read()
            else: m = b'' if '-n' in a else a[a.index('-m') + 1].encode()
            await w.send(pkt(0x30 | ('-r' in a), s(topic) + m)); await asyncio.sleep(0.1)
        else:
            await w.send(pkt(0x82, b'\x00\x01' + s(topic) + b'\x00')); await w.recv()
            d = await asyncio.wait_for(w.recv(), 6)
            i = 1
            while d[i] & 128: i += 1
            body = d[i + 1:]; n = int.from_bytes(body[:2], 'big'); sys.stdout.reconfigure(encoding='utf-8'); print(body[2 + n:].decode())

if __name__ == "__main__":
    asyncio.run(broker() if sys.argv[1] == "broker" else client(sys.argv[1:]))
