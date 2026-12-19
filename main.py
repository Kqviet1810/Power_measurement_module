"""Điểm vào chương trình: python main.py  (hoặc DoCongSuatLo.exe)."""
import os
import sys
import traceback


def _log_error(text: str) -> None:
    try:
        from app.settings import base_dir
        with open(os.path.join(base_dir(), "loi.log"), "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass


def main(argv: list[str]) -> int:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    from app import settings
    from app.gui import App

    smoke = "--smoke" in argv
    base = os.environ.get("DOCONGSUAT_HOME") or settings.base_dir()
    os.makedirs(os.path.join(base, "logs"), exist_ok=True)
    s = settings.load(base)
    app = App(base, s, smoke=smoke)

    def on_error(exc, val, tb):
        text = "".join(traceback.format_exception(exc, val, tb))
        _log_error(text)
        try:
            from tkinter import messagebox
            messagebox.showerror("Lỗi chương trình", f"{val}\n\nChi tiết đã ghi vào file loi.log")
        except Exception:
            pass

    app.report_callback_exception = on_error
    app.mainloop()
    if smoke:
        print("SMOKE OK" if app.smoke_ok else "SMOKE FAIL")
        return 0 if app.smoke_ok else 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        _log_error(traceback.format_exc())
        raise
