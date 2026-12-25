"""Xem thử docs/index.html trên máy, kèm đồng hồ DTSU666 GIẢ ngay trong trình duyệt (không cần phần cứng).

    python tools/sim/preview.py            rồi mở http://127.0.0.1:8765/
    Bấm "Cáp USB" -> "Chọn cổng và đọc đồng hồ" là đồng hồ giả chạy. Trang tự tải lại khi index.html đổi.
    python tools/sim/preview.py --real     không chèn giả lập, dùng cổng COM thật (Chrome/Edge)
"""
import functools
import http.server
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
PORT = 8765

MOCK = r"""<script>
(() => {
  const crc = (u) => { let c = 0xFFFF; for (const b of u) { c ^= b; for (let k = 0; k < 8; k++) c = (c & 1) ? (c >>> 1) ^ 0xA001 : c >>> 1; } return c; };
  const f32 = (v) => { const d = new DataView(new ArrayBuffer(4)); d.setFloat32(0, v); return [d.getUint16(0), d.getUint16(2)]; };
  const t0 = Date.now();
  let kwh = 1234.5, last = t0;
  function values() {
    const s = (Date.now() - t0) / 1000;
    const p = 85 + 30 * Math.sin(s / 20) + 4 * Math.sin(s / 3);            // kW, dao động quanh ngưỡng 100 kW
    kwh += p * (Date.now() - last) / 3.6e6; last = Date.now();
    const i = p * 1000 / (3 * 230 * 0.95) / 80 * 1000;                     // thứ cấp, 0,001 A
    return { 0x2006: 2292, 0x2008: 2300, 0x200A: 2308, 0x200C: i, 0x200E: i * 0.98, 0x2010: i * 1.02,
             0x2012: p * 125, 0x202A: 950, 0x2044: 5000 + 3 * Math.sin(s / 9), 0x101E: kwh };
  }
  Object.defineProperty(navigator, 'serial', { configurable: true, value: { requestPort: async () => {
    let ctl, closed = false;
    const port = {
      readable: null, writable: null,
      async open() {
        closed = false;
        this.readable = new ReadableStream({ start(c) { ctl = c; }, cancel() { closed = true; } });
        this.writable = new WritableStream({ write(chunk) {
          const rq = Array.from(chunk);
          if (rq.length !== 8 || crc(rq.slice(0, 6)) !== (rq[6] | rq[7] << 8)) return;
          const a = rq[2] << 8 | rq[3], n = rq[4] << 8 | rq[5], T = values(), regs = [];
          if (a === 6) regs.push(80, 10);
          else for (let i = 0; i < n; i += 2) regs.push(...f32(T[a + i] ?? 0));
          const fr = [rq[0], 3, 2 * n]; for (const r of regs.slice(0, n)) fr.push(r >> 8, r & 255);
          const c = crc(fr); fr.push(c & 255, c >> 8);
          setTimeout(() => { if (!closed) ctl.enqueue(new Uint8Array(fr)); }, 15);
        } });
      },
      async setSignals() {},
      async close() { closed = true; try { ctl.close(); } catch (e) {} }
    };
    return port;
  } } });
  let seen = null;
  setInterval(async () => {
    try { const v = await (await fetch('/__v', { cache: 'no-store' })).text(); if (seen && v !== seen) location.reload(); seen = v; } catch (e) {}
  }, 1500);
})();
</script>
"""


REAL = False


class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/__v":
            return self.send(str((DOCS / "index.html").stat().st_mtime_ns).encode(), "text/plain")
        if path in ("/", "/index.html"):
            html = (DOCS / "index.html").read_text(encoding="utf-8").replace("<head>", "<head>\n" + ("" if REAL else MOCK), 1)
            return self.send(html.encode("utf-8"), "text/html; charset=utf-8")
        return super().do_GET()


if __name__ == "__main__":
    REAL = "--real" in sys.argv
    print(f"http://127.0.0.1:{PORT}/", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(H, directory=str(DOCS))).serve_forever()
