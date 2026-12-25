"""Kiểm giao diện bằng Chrome headless (Playwright): chạy  python tests_web/ui_check.py
Cần playwright và Chrome. Ảnh chụp lưu vào thư mục tạm, in đường dẫn ra màn hình."""
import http.server, json, os, sys, tempfile, threading, subprocess

from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "file://" + os.path.join(REPO, "docs", "index.html")
OUT = tempfile.mkdtemp(prefix="vtb669-ui-")
fails = []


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
    br = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for scheme, w, h in (("light", 360, 740), ("dark", 360, 740), ("light", 1280, 900), ("dark", 1280, 900)):
        print(f"== {scheme} {w}x{h}")
        ctx = br.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, device_scale_factor=1)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "api/live" not in m.text and "ERR_FAILED" not in m.text else None)
        pg.goto(PAGE + "#mau")
        pg.wait_for_timeout(600)
        st = pg.evaluate("window.__vtb.state().res.peak_kw")
        check("dữ liệu mẫu nạp được, kW đỉnh > 109", st > 109, st)
        ov = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("không tràn ngang", ov <= 0, ov)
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
        # tab trực tiếp
        pg.click("#tabbtn-live")
        pg.fill("#ip", f"127.0.0.1:{port}")
        pg.click("#connBtn"); pg.wait_for_timeout(900)
        txt = pg.inner_text("#liveBody")
        check("trực tiếp hiện số liệu", "108,40" in txt and "VƯỢT NGƯỠNG" in pg.inner_text("#overBanner"), txt[:120])
        check("msg được thoát HTML", "<b>" not in pg.inner_html("#liveFoot"))
        pg.screenshot(path=os.path.join(OUT, f"live_{scheme}_{w}.png"), full_page=True)
        pg.click("#discBtn")
        # IP sai: không treo
        pg.fill("#ip", "10.255.255.1"); pg.click("#connBtn"); pg.wait_for_timeout(5200)
        check("lỗi mạng được báo, giao diện vẫn sống", "Quá thời gian" in pg.inner_text("#liveMsg") or "Không kết nối" in pg.inner_text("#liveMsg"), pg.inner_text("#liveMsg"))
        pg.click("#discBtn")
        pg.fill("#ip", "a b;c"); pg.click("#connBtn")
        check("địa chỉ không hợp lệ bị chặn", "không hợp lệ" in pg.inner_text("#liveMsg"))
        check("không có lỗi JS/console", not errs, errs[:3])
        ctx.close()
    # chạm 2 ngón (mô phỏng bằng CDP) và in
    ctx = br.new_context(viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True, color_scheme="dark")
    pg = ctx.new_page(); pg.goto(PAGE + "#mau"); pg.wait_for_timeout(500)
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
