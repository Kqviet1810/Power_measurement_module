# Công cụ mô phỏng và thử

| Muốn thử | Dùng | Cần phần cứng |
|---|---|---|
| Giao diện web, đọc đồng hồ giả ngay trong trình duyệt | `python tools/sim/preview.py` (mở http://127.0.0.1:8765/) | Không |
| Toàn bộ giao diện tự động (cổng USB, chip CH340, MQTT đều giả) | `python tests_web/ui_check.py` | Không |
| ESP32 đọc đồng hồ giả qua dây RS485 thật | `python tools/sim/hil_check.py --meter COM4 --esp COM5` | ESP32, USB-RS485, module TTL-RS485 |
| Chỉ chạy đồng hồ giả (để xem trên web hay điện thoại) | `python tools/rs485_test/pc_slave.py --port COM4` | USB-RS485 |
| Không đọc được: tìm đúng chiều chân TX/RX | nạp `pin_probe/`, rồi `hil_check.py ... --probe` | như trên |
| Ngược lại: ESP32 giả làm đồng hồ cho web đọc | `tools/rs485_test/dtsu_simulator` | ESP32, USB-RS485 |

`mqtt_mini.py` là broker thay mosquitto; `ui_check.py` tự dùng khi máy không có mosquitto.

Thư viện: `pip install playwright websockets opencv-python-headless pyserial openpyxl` và Chrome (đặt biến `CHROME` nếu ở chỗ khác).

Đọc kết quả `pin_probe`: PHA A là ESP32 nhận IO16 phát IO13, PHA B là nhận IO13 phát IO16. Pha nào ESP32 nhận được "PC-hello" và PC nhận được "ESP-x" là chiều đúng.
