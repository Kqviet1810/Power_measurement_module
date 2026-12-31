"""Kiểm giao diện bằng Chrome headless (Playwright): chạy  python tests_web/ui_check.py
Cần playwright và Chrome. Ảnh chụp lưu vào thư mục tạm, in đường dẫn ra màn hình."""
import atexit, http.server, json, os, pathlib, shutil, sys, tempfile, threading, subprocess, time

from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = pathlib.Path(REPO, "docs", "index.html").as_uri()
CHROME = os.environ.get("CHROME") or next((p for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome") if os.path.exists(p)), None)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Không có mosquitto (vd. Windows) thì dùng broker tối giản trong tools/sim
if shutil.which("mosquitto_pub") is None:
    MINI = os.path.join(REPO, "tools", "sim", "mqtt_mini.py")
    _run, _popen = subprocess.run, subprocess.Popen
    _broker = _popen([sys.executable, MINI, "broker"])
    atexit.register(_broker.kill)
    time.sleep(1.5)
    def _fix(c):
        return [sys.executable, MINI, c[0][10:]] + c[1:] if c[0].startswith("mosquitto_") else c
    subprocess.run = lambda c, *a, **k: _run(_fix(c), *a, **k)
    subprocess.Popen = lambda c, *a, **k: _popen(_fix(c), *a, **(dict(k, encoding="utf-8") if k.get("text") else k))
OUT = tempfile.mkdtemp(prefix="vtb669-ui-")
fails = []



MOCK_SERIAL = r"""
(() => {
  const crc = (u) => { let c = 0xFFFF; for (const b of u) { c ^= b; for (let k = 0; k < 8; k++) c = (c & 1) ? (c >>> 1) ^ 0xA001 : c >>> 1; } return c; };
  const f32 = (v, swap) => { const d = new DataView(new ArrayBuffer(4)); d.setFloat32(0, v); const a = d.getUint16(0), b = d.getUint16(2); return swap ? [b, a] : [a, b]; };
  const regs = (addr, n, swap) => {
    const T = { 0x2006: 2200, 0x2008: 2210, 0x200A: 2190, 0x200C: 5000, 0x200E: 5100, 0x2010: 4900, 0x2012: 12500, 0x2014: 4100, 0x2016: 4200, 0x2018: 4200, 0x202A: 950, 0x2044: 5000, 0x101E: 1234.5 };
    const out = [];
    if (addr === 6) return [80, 10].slice(0, n);
    for (let i = 0; i < n; i += 2) { const v = T[addr + i] ?? 0; out.push(...f32(v, swap)); }
    return out.slice(0, n);
  };
  window.__serialLog = { opened: 0, closed: 0, writes: [], signals: null, baud: 0 };
  Object.defineProperty(navigator, 'serial', { configurable: true, value: { requestPort: async () => {
    let ctl, closed = false;
    const port = {
      readable: null, writable: null,
      async open(o) { window.__serialLog.opened++; window.__serialLog.baud = o.baudRate; const self = this;
        this.readable = new ReadableStream({ start(c) { ctl = c; if (window.__mock === 'esp') {
            let n = 0; const j = (p) => '@LIVE ' + JSON.stringify({ time: '2026-12-25 11:00:0' + (n % 10), p, kwh: 12.5, ia: 4, ib: 4, ic: 4, ua: 220, ub: 221, uc: 219, pf: 0.95, hz: 50, avg: p, avg_ready: 1, peak: p, thr: 100, over: 0, meter_ok: 1, time_ok: 1, rows: 5, errs: 0, msg: 'USB-TEST' }) + '\n';
            const tm = setInterval(() => { if (closed) return clearInterval(tm); n++; const line = 'rac roi khong phai json\n' + j(77.7 + n); const m = Math.floor(line.length / 2);
              ctl.enqueue(new TextEncoder().encode(line.slice(0, m))); setTimeout(() => { if (!closed) ctl.enqueue(new TextEncoder().encode(line.slice(m))); }, 30); }, 250);
          } }, cancel() { closed = true; } });
        this.writable = new WritableStream({ write(chunk) {
            window.__serialLog.writes.push(Array.from(chunk));
            if (window.__mock === 'esp') {
              const s = new TextDecoder().decode(chunk), say = (l) => setTimeout(() => { if (!closed) ctl.enqueue(new TextEncoder().encode('\n' + l + '\n')); }, 60);
              if (s === '@INFO\n') say('@NET {"id":"UITEST01","broker":1,"ssid":"' + (window.__ssid || '') + '","connected":0,"ip":"","ap":"BoDoCongSuat"}');
              if (s.startsWith('@WIFI ')) say('@WIFIOK');
              return;
            }
            const rq = Array.from(chunk); if (rq.length !== 8 || crc(rq.slice(0, 6)) !== (rq[6] | rq[7] << 8)) return;
            if (window.__mock === 'silent') return;
            const a = rq[2] << 8 | rq[3], n = rq[4] << 8 | rq[5];
            const body = []; for (const r of regs(a, n, window.__mock === 'swap')) body.push(r >> 8, r & 255);
            const fr = [rq[0], 3, 2 * n, ...body]; const c = crc(fr); fr.push(c & 255, c >> 8);
            setTimeout(() => { if (!closed) ctl.enqueue(new Uint8Array([...rq, ...fr])); }, 15);   // module tự dội lại yêu cầu rồi mới trả lời
          } });
      },
      async setSignals(s) { window.__serialLog.signals = s; },
      async close() { window.__serialLog.closed++; closed = true; try { ctl.close(); } catch (e) {} }
    };
    return port;
  } } });
})();
"""

def open_conn(pg):
    """Trên điện thoại phần kết nối được thu gọn: bấm nút đầu trang để mở. Máy tính: không làm gì."""
    if pg.is_visible("#addBtn") and pg.get_attribute("#addBtn", "aria-expanded") != "true":
        pg.click("#addBtn")

def check(name, cond, extra=""):
    print(("  ok   " if cond else "  LỖI  ") + name + (" " + str(extra) if extra and not cond else ""))
    if not cond:
        fails.append(name)


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/api/live"):
            body = json.dumps({"time": "2026-12-25 10:00:00", "p": 108.4, "kwh": 1500.2, "ia": 170.1, "ib": 168.2, "ic": 172.0,
                               "ua": 228.1, "ub": 227.5, "uc": 229.0, "pf": 0.93, "hz": 50.01, "avg": 101.2, "avg_ready": True,
                               "peak": 111.0, "thr": 100, "over": True, "meter_ok": True, "sd_ok": False, "time_ok": True,
                               "rows": 1234, "errs": 2, "msg": "<b>thử</b>"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers(); self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

# file CSV thật do Python sinh
csvdir = tempfile.mkdtemp(prefix="vtb669-csv-")
subprocess.run([sys.executable, "-I", os.path.join(REPO, "tests_web", "gen_expected.py"), csvdir], cwd=REPO, check=True, capture_output=True)

with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for scheme, w, h in (("light", 360, 740), ("dark", 360, 740), ("light", 1280, 900), ("dark", 1280, 900)):
        print(f"== {scheme} {w}x{h}")
        ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "WebSocket connection" not in m.text and "ERR_FAILED" not in m.text else None)
        pg.goto(PAGE + "#mau")
        pg.wait_for_timeout(600)
        st = pg.evaluate("window.__vtb.state().res.peak_kw")
        check("dữ liệu mẫu nạp được, kW đỉnh > 109", st > 109, st)
        ov = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("không tràn ngang", ov <= 0, ov)
        if w < 620:
            pg.click("#fsegChart"); pg.wait_for_timeout(400)
        # chart không rỗng: đếm pixel khác nền trong canvas P
        nz = pg.evaluate("""() => { const c=document.getElementById('cvP'); const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=3;i<d.length;i+=4) if(d[i]>0) n++; return n; }""")
        check("canvas P có nét vẽ", nz > 2000, nz)
        pg.screenshot(path=os.path.join(OUT, f"file_{scheme}_{w}.png"), full_page=True)
        if w == 1280 and scheme == "light":
            pg.locator("#cvP").scroll_into_view_if_needed(); pg.wait_for_timeout(100)
            box = pg.locator("#cvP").bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            span0 = pg.evaluate("window.__vtb.grp.x1 - window.__vtb.grp.x0")
            pg.mouse.move(x, y)
            pg.mouse.wheel(0, -600)
            pg.wait_for_timeout(200)
            span1 = pg.evaluate("window.__vtb.grp.x1 - window.__vtb.grp.x0")
            check("cuộn chuột phóng to", span1 < span0 * 0.7, (span0, span1))
            pg.mouse.move(x, y); pg.mouse.down(); pg.mouse.move(x - 150, y, steps=6); pg.mouse.up()
            x0b = pg.evaluate("window.__vtb.grp.x0")
            check("kéo chuột di chuyển", x0b > pg.evaluate("window.__vtb.grp.F0") + 1, x0b)
            pg.mouse.move(x + 20, y); pg.wait_for_timeout(150)
            pg.screenshot(path=os.path.join(OUT, "zoom_tooltip.png"))
            pg.click("#resetView"); pg.wait_for_timeout(150)
            check("đặt lại", abs(pg.evaluate("window.__vtb.grp.x1 - window.__vtb.grp.x0") - span0) < 1)
            # đổi ngưỡng
            pg.fill("#thr", "105"); pg.wait_for_timeout(200)
            check("ngưỡng lưu localStorage", pg.evaluate("localStorage.getItem('vtb669.thr')") == "105")
            with pg.expect_download() as dl:
                pg.click("#dlReport")
            p = dl.value.path(); txt = open(p, encoding="utf-8-sig").read()
            check("tải báo cáo CSV", "Công suất đỉnh;" in txt and "Giữ 110 kW" in txt)
        # nạp file CSV thật nhiều file
        pg.set_input_files("#fileInput", [os.path.join(csvdir, "b_comma.csv"), os.path.join(csvdir, "a_semi.csv")])
        pg.wait_for_timeout(1200)
        s = pg.evaluate("(() => { const s=window.__vtb.state(); return [s.files, s.rows, s.res.gaps]; })()")
        check("nạp 2 file thật, ghép lại", s[0] == 2 and s[1] == 1416 + 1424 and s[2] == 3, s)
        pg.screenshot(path=os.path.join(OUT, f"files_{scheme}_{w}.png"), full_page=True)
        # tab trực tiếp qua MQTT/WebSocket (cần mosquitto: tcp 1883 và websockets 9001 ở 127.0.0.1)
        LIVE = json.dumps({"time": "2026-12-25 10:00:00", "p": 108.4, "kwh": 1500.2, "ia": 170.1, "ib": 168.2, "ic": 172.0,
                           "ua": 228.1, "ub": 227.5, "uc": 229.0, "pf": 0.93, "hz": 50.01, "avg": 101.2, "avg_ready": 1,
                           "peak": 111.0, "thr": 100, "over": 1, "meter_ok": 1, "sd_ok": 0, "time_ok": 1,
                           "rows": 1234, "errs": 2, "msg": "<b>thử</b>"}, ensure_ascii=False)
        pub = lambda t, m, r=True: subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-t", t, "-m", m] + (["-r"] if r else []), check=True)
        pub("vtb669/UITEST01/live", LIVE); pub("vtb669/UITEST01/online", "online")
        # mở trang lần đầu: thấy ngay bảng điều khiển chạy dữ liệu mẫu, không phải màn hình trống
        pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(1800)
        check("mở trang là thấy ngay tab Trực tiếp", pg.is_visible("#tab-live") and not pg.is_visible("#tab-file"))
        check("dữ liệu mẫu chạy ngay (có số công suất)", pg.inner_text("#gNum").replace(",", "").replace(".", "").isdigit() and "mẫu" in pg.inner_text("#gMode").lower(), pg.inner_text("#gNum"))
        if w < 620:
            check("điện thoại: phần kết nối thu gọn", not pg.is_visible("#pairBox"))
            fits = pg.evaluate("document.getElementById('liveSmall').getBoundingClientRect().bottom <= document.querySelector('.tabs').getBoundingClientRect().top")
            check("điện thoại: công suất, ô số và ba pha nằm trọn một màn hình", fits)
        if w < 620:
            open_conn(pg); pg.mouse.click(w / 2, h - 200); pg.wait_for_timeout(200)
            check("điện thoại: bấm ra ngoài thì bảng kết nối đóng", not pg.is_visible("#pairBox"))
        pg.click("#tabbtn-chart"); pg.wait_for_timeout(400)
        ink = pg.evaluate("""() => ['cvL','cvLI','cvLU'].map(id => { const c=document.getElementById(id); const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data; let n=0; for(let i=3;i<d.length;i+=4) if(d[i]) n++; return n; })""")
        check("tab Biểu đồ vẽ đủ công suất, dòng, áp", pg.is_visible("#tab-chart") and min(ink) > 1000, ink)
        if w < 620:
            still = "() => { const m=[...document.querySelectorAll('main')].find(x=>!x.hidden); return [document.documentElement.scrollHeight - innerHeight, m.scrollHeight - m.clientHeight]; }"
            v = pg.evaluate(still); check("điện thoại: tab Biểu đồ không cuộn", max(v) <= 1, v)
            pg.click("#tabbtn-live"); pg.wait_for_timeout(300)
            v = pg.evaluate(still); check("điện thoại: tab Trực tiếp không cuộn", max(v) <= 1, v)
        pg.click("#tabbtn-live")
        open_conn(pg)
        check("có nút quét QR và ô nhập mã", pg.is_visible("#scanBtn") and pg.is_visible("#devId"))
        pg.screenshot(path=os.path.join(OUT, f"first_{scheme}_{w}.png"), full_page=True)
        n1 = pg.evaluate("window.__vtb.live.id"); t1 = pg.inner_text("#liveFoot"); pg.wait_for_timeout(2200)
        check("dữ liệu mẫu cập nhật theo thời gian", pg.inner_text("#liveFoot") != t1, (t1, pg.inner_text("#liveFoot")))
        pg.goto(PAGE + "#id=UITEST01&b=ws%3A%2F%2F127.0.0.1%3A9001"); pg.reload(); pg.wait_for_timeout(1500)
        txt = pg.inner_text("#liveBody")
        check("trang tự vào tab trực tiếp từ link có mã", pg.is_visible("#liveBody"))
        check("trực tiếp hiện số liệu", "108,4" in txt and "VƯỢT NGƯỠNG" in pg.inner_text("#overBanner"), txt[:120])
        check("báo thiết bị trực tuyến", "trực tuyến" in pg.inner_text("#onlineBadge"), pg.inner_text("#onlineBadge"))
        check("msg được thoát HTML", "<b>" not in pg.inner_html("#liveFoot"))
        pg.screenshot(path=os.path.join(OUT, f"live_{scheme}_{w}.png"), full_page=True)
        # thiết bị ngoại tuyến
        pub("vtb669/UITEST01/online", "offline"); pg.wait_for_timeout(600)
        check("báo thiết bị ngoại tuyến", "ngoại tuyến" in pg.inner_text("#liveMsg") and "ngoại tuyến" in pg.inner_text("#onlineBadge"), pg.inner_text("#liveMsg"))
        pub("vtb669/UITEST01/online", "online"); pg.wait_for_timeout(600)
        # tin mới tới thì cập nhật
        pub("vtb669/UITEST01/live", LIVE.replace("108.4", "55.5").replace("2026-12-25 10:00:00", "2026-12-25 10:00:03")); pg.wait_for_timeout(600)
        check("cập nhật số liệu mới", "55,5" in pg.inner_text("#liveBig"), pg.inner_text("#liveBig")[:80])
        # mã QR của thiết bị: vẽ ra rồi giải mã ngược phải ra đúng đường dẫn
        open_conn(pg); pg.click("#qrBtn"); pg.wait_for_timeout(300)
        qp = os.path.join(OUT, f"qr_{scheme}_{w}.png"); pg.locator("#qrCv").screenshot(path=qp)
        import cv2
        qimg = cv2.imread(qp); qv, _, _ = cv2.QRCodeDetector().detectAndDecode(cv2.resize(qimg, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST))
        check("mã QR giải ra đúng đường dẫn có mã thiết bị", "#id=UITEST01" in qv and qv.startswith("http"), qv)
        pg.keyboard.press("Escape"); check("Esc đóng cửa sổ QR", not pg.is_visible("#modal"))
        # quét QR bằng camera (giả lập BarcodeDetector và camera)
        pg.add_init_script("""window.BarcodeDetector = class { constructor(){} async detect(){ return [{rawValue:'https://kqviet1810.github.io/Power_measurement_module/#id=SCANTEST&b=hivemq'}]; } };
          navigator.mediaDevices.getUserMedia = async () => { const c=document.createElement('canvas'); c.width=64;c.height=64; return c.captureStream(5); };""")
        open_conn(pg); pg.click("#discBtn"); pg.reload(); pg.wait_for_timeout(900)
        open_conn(pg); pg.click("#scanBtn"); pg.wait_for_timeout(1500)
        check("quét QR xong tự nối đúng thiết bị", "SCAN-TEST" in pg.inner_text("#devShow") and not pg.is_visible("#scanV"), pg.inner_text("#devShow"))
        pg.wait_for_timeout(3500); pg.keyboard.press("Escape")   # hộp hỏi mật khẩu hiện sau khi nối được máy chủ
        # đổi thiết bị, mã sai, máy chủ không tới được
        open_conn(pg); pg.click("#discBtn")
        open_conn(pg); pg.fill("#devId", "a b;c"); pg.click("#connBtn")
        check("mã không hợp lệ bị chặn", "không hợp lệ" in pg.inner_text("#liveMsg"))
        pg.goto(PAGE + "#id=UITEST01&b=ws%3A%2F%2F127.0.0.1%3A1"); pg.reload(); pg.wait_for_timeout(1800)
        check("máy chủ không tới được: báo lỗi, giao diện vẫn sống", "Thử lại sau" in pg.inner_text("#liveMsg"), pg.inner_text("#liveMsg"))
        open_conn(pg); pg.click("#discBtn")
        subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-t", "vtb669/UITEST01/live", "-r", "-n"]); subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-t", "vtb669/UITEST01/online", "-r", "-n"])
        check("không có lỗi JS/console", not errs, errs[:3])
        ctx.close()
    # đọc qua cáp USB (Web Serial giả lập)
    sealed = os.path.join(OUT, "sealed.bin")
    with open(sealed, "wb") as fh: fh.write(bytes.fromhex("4531000102030405060708090a0b4ae6e9790d5508d4cb1f277141acd89eee520dd135830c8f4870bf185c3fcc367cd93e73e724c9921135ba64c4017ce4c9c19c5c2b57fd6413376dc455d0b414d9b549ad0ed51639c75e4db7fe1e53692273249d5ff292"))
    mq = lambda *a: subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-r", "-t", *a], check=True)
    mq("vtb669/UITEST01/live", "-f", sealed)
    ctx = br.new_context(viewport={"width": 390, "height": 760}, has_touch=True, is_mobile=True); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    link = PAGE + "#id=UITEST01&b=ws%3A%2F%2F127.0.0.1%3A9001"
    pg.goto(link); pg.wait_for_timeout(2500)
    check("[mật khẩu] quét QR xong thì hỏi mật khẩu, chưa hiện số", pg.is_visible("#pwIn") and not pg.is_visible("#liveBody"))
    pg.fill("#pwIn", "ABCDE99999"); pg.click("#pwOk"); pg.wait_for_timeout(600)
    check("[mật khẩu] sai thì báo và vẫn hỏi", "không đúng" in pg.inner_text("#pwErr") and not pg.is_visible("#liveBody"))
    pg.fill("#pwIn", "abcde23456"); pg.click("#pwOk"); pg.wait_for_timeout(600)
    check("[mật khẩu] đúng thì hiện số liệu", not pg.is_visible("#modal") and pg.inner_text("#gNum") == "42,5", pg.inner_text("#gNum"))
    pg.reload(); pg.wait_for_timeout(2500)
    check("[mật khẩu] mở lại không phải nhập nữa", not pg.is_visible("#modal") and pg.inner_text("#gNum") == "42,5")
    mq("vtb669/UITEST01/live", "-m", '{"p":999,"time":"x"}'); pg.wait_for_timeout(700)
    check("[mật khẩu] tin giả không mã hoá bị bỏ qua", pg.inner_text("#gNum") == "42,5", pg.inner_text("#gNum"))
    pg.click("#guideBtn"); pg.wait_for_timeout(300)
    check("[hướng dẫn] nút quyển sách mở hướng dẫn", "Nối WiFi lần đầu" in pg.inner_text("#mBox") and "Đổi sang WiFi khác" in pg.inner_text("#mBox"))
    pg.screenshot(path=os.path.join(OUT, "guide.png")); pg.keyboard.press("Escape")
    mq("vtb669/UITEST01/live", "-n")
    pg.goto(PAGE + "#id=NODATA22&b=ws%3A%2F%2F127.0.0.1%3A9001"); pg.reload(); pg.wait_for_timeout(2500)
    pg.fill("#pwIn", "ABCDE23456"); pg.click("#pwOk"); pg.wait_for_timeout(8500)
    check("[wifi lần đầu] bộ đo chưa lên mạng thì hiện hướng dẫn nối WiFi", pg.is_visible("#wifiHelp") and "BoDoCongSuat" in pg.inner_text("#mBox"))
    pg.screenshot(path=os.path.join(OUT, "wifihelp.png"))
    check("[mật khẩu] không lỗi JS", not errs, errs); ctx.close()

    for mode in ("esp", "meter", "swap", "silent"):
        ctx = br.new_context(viewport={"width": 1280, "height": 900}, color_scheme="dark")
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.add_init_script(MOCK_SERIAL + "window.__mock=%r;" % mode)
        pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(1200)
        open_conn(pg); pg.click("#usbBtn"); pg.wait_for_timeout(200)
        check(f"[usb {mode}] hộp thoại cáp USB mở", pg.is_visible("#uEsp") and pg.is_visible("#usbMeterSum"))
        if mode == "esp":
            pg.click("#uEsp"); pg.wait_for_timeout(1800)
            lg = pg.evaluate("window.__serialLog")
            check("[usb esp] mở cổng 115200 và tắt DTR/RTS", lg["baud"] == 115200 and lg["signals"] == {"dataTerminalReady": False, "requestToSend": False}, lg)
            check("[usb esp] hiện số liệu từ dòng @LIVE (bỏ dòng rác, ghép mảnh)", __import__("re").search(r"(^|\n)(7[89]|8\d|9\d),7\n", pg.inner_text("#liveBig")) is not None, pg.inner_text("#liveBig")[:80])
            check("[usb esp] báo đang nhận qua USB", "USB" in pg.inner_text("#onlineBadge") and "USB" in pg.inner_text("#devShow"), pg.inner_text("#onlineBadge"))
            check("[usb esp] không có nhãn 'không rõ'", "không rõ" not in pg.inner_text("#badges"), pg.inner_text("#badges"))
            check("[usb esp] ẩn nút QR", not pg.is_visible("#qrBtn"))
            open_conn(pg); pg.click("#discBtn"); pg.wait_for_timeout(500)
            lg = pg.evaluate("window.__serialLog")
            check("[usb esp] Đổi thiết bị: đóng cổng và về dữ liệu mẫu", lg["closed"] == 1 and "mẫu" in pg.inner_text("#gMode").lower(), (lg["closed"], pg.inner_text("#gMode")))
        else:
            pg.click("#usbMeterSum"); pg.fill("#uInt", "1"); pg.fill("#uThr", "50")
            pg.click("#uMeter"); pg.wait_for_timeout(3500)
            if mode == "silent":
                check("[usb silent] đồng hồ không trả lời: báo lỗi dây A/B", "không có phản hồi" in pg.inner_text("#liveMsg").lower() or "Không có phản hồi" in pg.inner_text("#liveMsg"), pg.inner_text("#liveMsg"))
            else:
                big = pg.inner_text("#liveBig")
                check(f"[usb {mode}] đọc ra 100 kW (12500 × CT 80 / 10)", "100,0" in big or "100" in big.split("\n")[0], big[:100])
                check(f"[usb {mode}] dòng trạng thái nêu địa chỉ và CT", "CT 80" in pg.inner_text("#liveMsg"), pg.inner_text("#liveMsg"))
                if mode == "swap": check("[usb swap] tự nhận word đảo", "word đảo" in pg.inner_text("#liveMsg"), pg.inner_text("#liveMsg"))
                check(f"[usb {mode}] điện áp 220 V, dòng 400 A trong ô pha", "220" in pg.inner_text("#liveSmall") and "400" in pg.inner_text("#liveSmall"), pg.inner_text("#liveSmall")[:120])
                check(f"[usb {mode}] vượt ngưỡng 50 kW được báo", pg.is_visible("#csvBtn") and pg.is_visible("#anaBtn"))
                pg.wait_for_timeout(1800)
                with pg.expect_download() as dl: pg.click("#csvBtn")
                path = dl.value.path(); csv = open(path, encoding="utf-8-sig").read()
                lines = csv.strip().splitlines()
                check(f"[usb {mode}] CSV có tiêu đề và >= 2 dòng, đúng định dạng app", lines[0].startswith("Thời gian;P (kW);Điện năng (kWh)") and len(lines) >= 3 and lines[1].split(";")[1] == "100,000", lines[:3])
                if mode == "meter":
                    pg.click("#anaBtn"); pg.wait_for_timeout(800)
                    check("[usb meter] 'Phân tích phiên này' mở tab phân tích với dữ liệu", pg.is_visible("#tab-file") and "100" in pg.inner_text("#tab-file"), pg.inner_text("#tab-file")[:100])
        check(f"[usb {mode}] không có lỗi JS", not errs, errs[:3])
        ctx.close()
    # phiên đo được lưu lại, xuất Excel, tự dừng theo giờ
    import io, zipfile, functools, xml.dom.minidom
    ctx = br.new_context(viewport={"width": 1280, "height": 900}, color_scheme="dark")
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: d.accept())
    pg.add_init_script(MOCK_SERIAL + "window.__mock='meter';")
    pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(800)
    open_conn(pg); pg.click("#usbBtn"); pg.click("#usbMeterSum"); pg.fill("#uInt", "1"); pg.fill("#uThr", "50"); pg.fill("#uHours", "0.0015"); pg.click("#uMeter")
    pg.wait_for_timeout(2500)
    check("[phiên] đang ghi: có thanh trạng thái và nút Dừng đo", pg.is_visible("#recBar") and pg.inner_text("#discBtn") == "Dừng đo", pg.inner_text("#discBtn"))
    pg.screenshot(path=os.path.join(OUT, "recording.png"), full_page=True)
    pg.wait_for_timeout(5500)
    check("[phiên] tự dừng khi hết giờ", "Đã đo xong" in pg.inner_text("#recBar") and pg.evaluate("window.__serialLog.closed") == 1, pg.inner_text("#recBar"))
    pg.reload(); pg.wait_for_timeout(1200)
    check("[phiên] tải lại trang vẫn còn phiên đã lưu", pg.is_visible("#sessBox") and pg.locator("#sessList li").count() == 1)
    pg.screenshot(path=os.path.join(OUT, "sessions.png"), full_page=True)
    with pg.expect_download() as dl: pg.click("#sessList [data-act=csv]")
    lines = open(dl.value.path(), encoding="utf-8-sig").read().strip().splitlines()
    check("[phiên] tải CSV từ phiên đã lưu", len(lines) >= 5 and lines[1].split(";")[1] == "100,000", lines[:2])
    with pg.expect_download() as dl: pg.click("#sessList [data-act=xlsx]")
    xp = os.path.join(OUT, "phien.xlsx"); dl.value.save_as(xp)
    z = zipfile.ZipFile(xp)
    check("[excel] zip hợp lệ và mọi phần là XML đúng", z.testzip() is None and all(xml.dom.minidom.parseString(z.read(n)) for n in z.namelist()))
    import openpyxl
    wb = openpyxl.load_workbook(xp)
    check("[excel] 3 sheet, số liệu đúng", wb.sheetnames == ["Tóm tắt", "Dữ liệu", "Biểu đồ"] and wb["Dữ liệu"].max_row == len(lines) and wb["Dữ liệu"]["B2"].value == 100 and wb["Dữ liệu"]["A2"].is_date, (wb.sheetnames, wb["Dữ liệu"].max_row))
    check("[excel] có 2 biểu đồ", sum(n.startswith("xl/charts/chart") for n in z.namelist()) == 2)
    pg.click("#sessList [data-act=view]"); pg.wait_for_timeout(800)
    check("[phiên] xem biểu đồ phiên đã lưu", pg.is_visible("#tab-file") and pg.evaluate("window.__vtb.state().rows") == len(lines) - 1)
    with pg.expect_download() as dl: pg.click("#dlXlsx")
    check("[excel] tải từ tab xem file", dl.value.suggested_filename.endswith(".xlsx"))
    pg.click("#tabbtn-live"); pg.click("#sessList [data-act=del]"); pg.wait_for_timeout(500)
    check("[phiên] xóa được", not pg.is_visible("#sessBox"))
    check("[phiên] không có lỗi JS", not errs, errs[:3])
    ctx.close()
    # mở lại được khi mất mạng (service worker)
    class Docs(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    ds = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Docs, directory=os.path.join(REPO, "docs")))
    threading.Thread(target=ds.serve_forever, daemon=True).start()
    ctx = br.new_context(); pg = ctx.new_page()
    pg.goto("http://localhost:%d/" % ds.server_address[1]); pg.evaluate("navigator.serviceWorker.ready.then(() => 1)"); pg.wait_for_timeout(500)
    ds.shutdown(); ds.server_close(); ctx.set_offline(True)
    pg.reload(); pg.wait_for_timeout(1200)
    check("[offline] mất mạng và máy chủ vẫn mở được trang", pg.is_visible("#gNum") and pg.inner_text("#gNum") != "--", pg.title())
    ctx.close()
    # sửa ngưỡng ngay trên màn Trực tiếp
    ctx = br.new_context(viewport={"width": 1280, "height": 900}); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(800)
    check("[ngưỡng] mặc định theo dữ liệu mẫu", pg.input_value("#kThr") == "100", pg.input_value("#kThr"))
    pg.fill("#kThr", "20"); pg.wait_for_timeout(1300)
    check("[ngưỡng] hạ ngưỡng thì báo vượt ngay", pg.is_visible("#overBanner") and "20 kW" in pg.inner_text("#gThrT"), pg.inner_text("#gState"))
    pg.locator("#kThr").blur(); pg.reload(); pg.wait_for_timeout(1300)
    check("[ngưỡng] tải lại trang vẫn giữ", pg.input_value("#kThr") == "20" and pg.input_value("#thr") == "20", pg.input_value("#kThr"))
    pg.fill("#kThr", ""); pg.locator("#kThr").blur(); pg.wait_for_timeout(1300)
    check("[ngưỡng] xoá trống thì về số của bộ đo", pg.input_value("#kThr") == "100" and not pg.is_visible("#overBanner"), pg.input_value("#kThr"))
    check("[ngưỡng] không có lỗi JS", not errs, errs[:3])
    ctx.close()
    # điện thoại Android: đọc ESP32 qua WebUSB (chip CH340 giả lập)
    MOCK_USB = r"""
    (() => {
      window.__usbLog = { ctl: [], closed: 0, claimed: [] };
      let q = [], wake = null, tm = 0, dead = false;
      const push = (s) => { q.push(new TextEncoder().encode(s)); if (wake) { wake(); wake = null; } };
      const dev = {
        vendorId: 0x1a86, productId: 0x7523,
        configuration: { interfaces: [{ interfaceNumber: 0, alternate: { interfaceClass: 255, endpoints: [{ type: 'bulk', direction: 'in', endpointNumber: 2 }, { type: 'bulk', direction: 'out', endpointNumber: 2 }, { type: 'interrupt', direction: 'in', endpointNumber: 1 }] } }] },
        async open() { dead = false; let n = 0; tm = setInterval(() => { n++; const line = '@LIVE ' + JSON.stringify({ time: 't' + n, p: 42.5, kwh: 1, ia: 1, ib: 1, ic: 1, ua: 220, ub: 220, uc: 220, pf: 1, hz: 50, avg: 42.5, avg_ready: 1, peak: 43, thr: 100, over: 0, meter_ok: 1 }) + '\n';
            for (let i = 0; i < line.length; i += 32) push(line.slice(i, i + 32)); }, 300); },
        async claimInterface(i) { window.__usbLog.claimed.push(i); },
        async controlTransferOut(s, d) { window.__usbLog.ctl.push([s.request, s.value, s.index]); return { status: 'ok' }; },
        async controlTransferIn() { return { status: 'ok', data: new DataView(new ArrayBuffer(2)) }; },
        async transferIn() { while (!q.length) { await new Promise(r => { wake = r; }); if (dead) throw new Error('closed'); } const b = q.shift(); return { status: 'ok', data: new DataView(b.buffer) }; },
        async transferOut(ep, d) { window.__usbLog.written = (window.__usbLog.written || '') + new TextDecoder().decode(d); return { status: 'ok' }; },
        async close() { dead = true; clearInterval(tm); window.__usbLog.closed++; if (wake) { wake(); wake = null; } }
      };
      Object.defineProperty(navigator, 'usb', { configurable: true, value: { requestDevice: async () => dev } });
      Object.defineProperty(navigator, 'serial', { configurable: true, value: undefined });
    })();
    """
    ctx = br.new_context(viewport={"width": 390, "height": 800}, user_agent="Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/150.0 Mobile Safari/537.36")
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script(MOCK_USB)
    pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(800)
    open_conn(pg); pg.click("#usbBtn"); check("[webusb] Android: nút đọc cáp bấm được", pg.is_enabled("#uEsp"))
    pg.click("#uEsp"); pg.wait_for_timeout(1500)
    lg = pg.evaluate("window.__usbLog")
    check("[webusb] hiện số liệu từ ESP32", pg.inner_text("#gNum") == "42,5", pg.inner_text("#gNum"))
    check("[webusb] CH340: đặt 115200 và nhả DTR/RTS", [0x9a, 0x1312, 0xcc83] in lg["ctl"] and [0xa4, 0xff, 0] in lg["ctl"] and lg["claimed"] == [0], lg["ctl"])
    open_conn(pg); pg.click("#discBtn"); pg.wait_for_timeout(600)
    check("[webusb] ngắt thì đóng thiết bị", pg.evaluate("window.__usbLog.closed") == 1)
    check("[webusb] không có lỗi JS", not errs, errs[:3])
    ctx.close()
    # cài WiFi qua cáp USB và tải ảnh QR
    ctx = br.new_context(viewport={"width": 1280, "height": 900}); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script(MOCK_SERIAL + "window.__mock='esp';")
    pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(800)
    open_conn(pg); pg.click("#usbBtn"); pg.click("#uEsp"); pg.wait_for_timeout(3000)
    check("[wifi] có nút WiFi và QR khi nối ESP32 qua cáp", pg.is_visible("#wifiBtn") and pg.is_visible("#qrBtn"))
    pg.click("#wifiBtn"); pg.wait_for_timeout(500)
    check("[wifi] báo tình trạng mạng", "chưa cài WiFi" in pg.inner_text("#wState"), pg.inner_text("#wState"))
    pg.fill("#wSsid", "Nhà máy 2"); pg.fill("#wPass", "123"); pg.click("#wSave")
    check("[wifi] chặn mật khẩu quá ngắn", "8 đến 63" in pg.inner_text("#wMsg"))
    pg.fill("#wPass", "matkhau123"); pg.click("#wSave"); pg.wait_for_timeout(500)
    sent = pg.evaluate("window.__serialLog.writes.map(a=>String.fromCharCode(...a)).join('')")
    want = "@WIFI " + "Nhà máy 2".encode().hex() + " " + "matkhau123".encode().hex() + "\n"
    check("[wifi] gửi đúng lệnh qua cáp", want in sent, sent)
    check("[wifi] báo đã lưu", "Đã lưu" in pg.inner_text("#wMsg"), pg.inner_text("#wMsg"))
    pg.keyboard.press("Escape"); pg.click("#qrBtn"); pg.wait_for_timeout(300)
    if not pg.is_visible("#qrSave"):
        pg.wait_for_timeout(6000); pg.click("#qrBtn")
    with pg.expect_download() as dl: pg.click("#qrSave")
    qp = os.path.join(OUT, "qr_label.png"); dl.value.save_as(qp)
    import cv2, numpy
    qv = cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(numpy.fromfile(qp, numpy.uint8), cv2.IMREAD_COLOR))[0]
    check("[qr] ảnh tải về quét ra đúng thiết bị", dl.value.suggested_filename == "qr_UITE-ST01.png" and qv.startswith("https://") and "#id=UITEST01" in qv, qv)
    check("[wifi] không có lỗi JS", not errs, errs[:3])
    ctx.close()
    # tab Cài đặt: điều khiển bộ đo qua MQTT, bộ đo giả nói đúng giao thức (tools/dev/fake_device.mjs)
    fake = subprocess.Popen(["node", os.path.join(REPO, "tools", "dev", "fake_device.mjs"), "ws://127.0.0.1:9001", "DEVTEST2", "ABCDE23456"])
    atexit.register(fake.kill)
    time.sleep(1.5)
    for w, h in ((360, 640), (1280, 850)):
        ctx = br.new_context(viewport={"width": w, "height": h}, has_touch=w < 620, is_mobile=w < 620, accept_downloads=True); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        tag = f"[cài đặt {w}]"
        pg.goto(PAGE + "#id=DEVTEST2&b=ws%3A%2F%2F127.0.0.1%3A9001"); pg.wait_for_timeout(2500)
        pg.fill("#pwIn", "ABCDE23456"); pg.click("#pwOk"); pg.wait_for_timeout(800)
        said = lambda t: pg.wait_for_function("t => document.getElementById('devMsg').textContent.includes(t)", arg=t, timeout=30000)
        def fits(name):
            if w >= 620: return
            v = pg.evaluate("(() => { const m=document.getElementById('tab-dev'); return [document.documentElement.scrollHeight - innerHeight, m.scrollHeight - m.clientHeight]; })()")
            check(f"{tag} mục {name} không cuộn cả trang", max(v) <= 1, v)
            pg.screenshot(path=os.path.join(OUT, f"dev_{name}_{w}.png"))
        pg.click("#liveFoot .ctbtn"); pg.fill("#ctIn", "160"); pg.click("#ctOk"); pg.wait_for_timeout(300)
        check(f"{tag} đặt CT trên trang thì dòng được tính lại", pg.inner_text("#iA").startswith("80,2"), pg.inner_text("#iA"))
        pg.click("#liveFoot .ctbtn"); pg.click("#ctClear"); pg.wait_for_timeout(300)
        check(f"{tag} trả về theo bộ đo", pg.inner_text("#iA").startswith("40,1"), pg.inner_text("#iA"))
        pg.click("#tabbtn-dev"); pg.wait_for_function("document.getElementById('infoList').textContent.includes('192.168.1.50')")
        check(f"{tag} hiện thông tin bộ đo", "192.168.1.50" in pg.inner_text("#infoList")); fits("info")
        pg.click("#dseg [data-d=cfg]"); pg.wait_for_function("document.querySelector('#d-cfg [name=intv]').value !== ''"); fits("cfg")
        pg.fill("#d-cfg [name=thr]", "120"); pg.click("#cfgSave"); said("Đã lưu")
        pg.click("#dseg [data-d=info]"); pg.click("#dseg [data-d=cfg]"); pg.wait_for_timeout(700)
        check(f"{tag} ngưỡng đã lưu vào bộ đo", pg.input_value("#d-cfg [name=thr]") == "120", pg.input_value("#d-cfg [name=thr]"))
        pg.click("#dseg [data-d=wifi]"); said("Đang dùng mạng"); pg.click("#scanNetBtn"); said("Chạm vào tên mạng")
        pg.click("#netList button:nth-child(2)"); check(f"{tag} chọn mạng từ danh sách", pg.input_value("#wfSsid") == "Van-phong"); fits("wifi")
        pg.fill("#wfPass", "ngan"); pg.click("#d-wifi [type=submit]")
        check(f"{tag} mật khẩu WiFi ngắn bị chặn", "8 ký tự" in pg.inner_text("#devMsg") and not pg.is_visible("#modal"))
        pg.fill("#wfPass", "matkhau123"); pg.click("#d-wifi [type=submit]"); check(f"{tag} đổi WiFi phải xác nhận", pg.is_visible("#cfYes"))
        pg.click("#cfYes"); said("Đã gửi")
        pg.click("#dseg [data-d=info]"); pg.click("#infoBtn"); pg.wait_for_function("document.getElementById('infoList').textContent.includes('Van-phong')")
        pg.click("#dseg [data-d=sd]"); pg.wait_for_selector("#sdList button"); fits("sd")
        with pg.expect_download() as dl: pg.locator("#sdList div", has_text="loi.log").get_by_role("button", name="Tải").click()
        check(f"{tag} tải file từ thẻ nhớ đúng nội dung", "Khởi động" in open(dl.value.path(), encoding="utf-8").read())
        pg.locator("#sdList div", has_text="data_").get_by_role("button", name="Mở").click()
        pg.wait_for_selector("#tab-file #result:not([hidden])", timeout=30000)
        check(f"{tag} mở file CSV của bộ đo ở tab File", pg.is_visible("#tab-file"))
        pg.click("#tabbtn-dev"); pg.click("#dseg [data-d=info]"); pg.click("#rebootBtn"); pg.click("#cfYes"); said("khởi động lại")
        pg.click("#infoBtn"); said("")
        check(f"{tag} sau khởi động lại vẫn ra lệnh được", "Van-phong" in pg.inner_text("#infoList"))
        check(f"{tag} không lỗi JS", not errs, errs[:3])
        pg.evaluate("localStorage.clear()"); ctx.close()
    fake.kill()
    subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-t", "vtb669/DEVTEST2/live", "-r", "-n"])
    # trình duyệt không có Web Serial
    ctx = br.new_context(viewport={"width": 1280, "height": 900}); pg = ctx.new_page()
    pg.add_init_script("Object.defineProperty(navigator, 'serial', { configurable: true, value: undefined });")
    pg.goto(PAGE); pg.evaluate("localStorage.clear()"); pg.reload(); pg.wait_for_timeout(800)
    open_conn(pg); pg.click("#usbBtn"); pg.wait_for_timeout(200)
    check("không có Web Serial: báo dùng Chrome/Edge, nút bị khóa", "Chrome hoặc Edge" in pg.inner_text("#mBox") and pg.is_disabled("#uEsp") and pg.is_disabled("#uMeter"))
    ctx.close()
    # chạm 2 ngón (mô phỏng bằng CDP) và in
    ctx = br.new_context(viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True, color_scheme="dark")
    pg = ctx.new_page(); pg.goto(PAGE + "#mau"); pg.wait_for_timeout(500)
    pg.click("#fsegChart"); pg.wait_for_timeout(400)
    b = pg.locator("#cvP").bounding_box()
    cdp = ctx.new_cdp_session(pg)
    def touch(typ, pts): cdp.send("Input.dispatchTouchEvent", {"type": typ, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(pts)]})
    cy = b["y"] + b["height"] / 2; cx = b["x"] + b["width"] / 2
    pg.evaluate("window.scrollTo(0,%d)" % (b["y"] - 100)); pg.wait_for_timeout(200)
    b = pg.locator("#cvP").bounding_box(); cy = b["y"] + b["height"] / 2
    s0 = pg.evaluate("window.__vtb.grp.x1 - window.__vtb.grp.x0")
    touch("touchStart", [(cx - 30, cy), (cx + 30, cy)])
    for k in range(1, 8): touch("touchMove", [(cx - 30 - k * 12, cy), (cx + 30 + k * 12, cy)])
    touch("touchEnd", [])
    pg.wait_for_timeout(200)
    s1 = pg.evaluate("window.__vtb.grp.x1 - window.__vtb.grp.x0")
    check("chụm 2 ngón phóng to", s1 < s0 * 0.7, (s0, s1))
    pg.emulate_media(media="print")
    pg.pdf(path=os.path.join(OUT, "print.pdf"), landscape=True, format="A4")
    ctx.close()
    br.close()
print("Ảnh/PDF ở:", OUT)
print("Kết quả UI:", "ĐẠT" if not fails else "CÓ LỖI: " + "; ".join(fails))
sys.exit(1 if fails else 0)
