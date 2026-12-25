"""Chép bộ tạo mã QR (giữa /*QR-BEGIN*/ và /*QR-END*/ trong docs/index.html) vào firmware để trang chủ của ESP32 vẽ được mã QR.
Chạy lại sau khi sửa bộ tạo QR:  python3 tools/gen_qr_header.py"""
import pathlib
root = pathlib.Path(__file__).resolve().parents[1]
html = (root / "docs" / "index.html").read_text(encoding="utf-8")
a = html.index("/*QR-BEGIN*/") + len("/*QR-BEGIN*/")
b = html.index("/*QR-END*/")
js = html[a:b].strip()
assert ')QRJS"' not in js
out = root / "firmware" / "esp32_power_logger" / "qr_js.h"
out.write_text('// Tạo tự động bởi tools/gen_qr_header.py từ docs/index.html. Đừng sửa tay.\n#pragma once\nstatic const char QR_JS[] = R"QRJS(\n' + js + '\n)QRJS";\n', encoding="utf-8")
print("Đã ghi", out, len(js), "byte")
