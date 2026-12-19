"""Tạo báo cáo HTML và Excel từ file CSV của một phiên đo."""
from __future__ import annotations

import os

from .report_html import write_html
from .report_xlsx import write_xlsx
from .session import load_meta, read_csv


def generate_reports(csv_path: str) -> dict:
    """Trả về {"html": đường dẫn, "xlsx": đường dẫn, "errors": [...]}. Không ném lỗi ra ngoài."""
    res: dict = {"html": None, "xlsx": None, "errors": []}
    folder = os.path.dirname(os.path.abspath(csv_path))
    try:
        samples = read_csv(csv_path)
    except Exception as e:      # noqa: BLE001
        res["errors"].append(f"Không đọc được file dữ liệu: {e}")
        return res
    if len(samples) < 2:
        res["errors"].append("Chưa đủ dữ liệu để làm báo cáo (cần ít nhất 2 điểm đo).")
        return res
    meta = load_meta(csv_path)
    for key, name, fn in (("html", "bao_cao.html", write_html), ("xlsx", "bao_cao.xlsx", write_xlsx)):
        path = os.path.join(folder, name)
        try:
            fn(path, samples, meta)
            res[key] = path
        except PermissionError:
            res["errors"].append(f"Không ghi được {name} (file đang mở trong Excel hoặc trình duyệt?). Đóng file rồi tạo lại.")
        except Exception as e:      # noqa: BLE001
            res["errors"].append(f"Lỗi tạo {name}: {e}")
    return res
