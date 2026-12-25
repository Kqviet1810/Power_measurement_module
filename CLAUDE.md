# CLAUDE.md – Bàn giao dự án Bộ đo công suất tiêu thụ

Ngày bàn giao: 2026-12-25. Người dùng nói tiếng Việt (xưng "mình/bạn"), làm việc chủ yếu với **ESP32 trong Arduino IDE**. Trả lời bằng tiếng Việt. File `HANDOFF.md` là bản cũ (giai đoạn thiết kế), đã lỗi thời: lấy file này làm chuẩn.

## 1. Mục tiêu
Tên dự án và giao diện là "Bộ đo công suất tiêu thụ" (dùng chung, không gắn với một máy). Lò VTB-669 là nơi lắp đầu tiên. Mã nội bộ (`vtb669/` trên MQTT, khóa lưu trong trình duyệt) giữ nguyên để tương thích.

Đo và ghi công suất suốt chu trình lò VTB-669 (tối đa khoảng 155 kW, 2 tủ 45 + 110 kW), liên tục trên 24 giờ, xem trên điện thoại và máy tính, xuất Excel/biểu đồ, cảnh báo vượt ngưỡng công suất đã xin điện lực (trung bình trượt 15 phút).

## 2. Phần cứng (BOM đã chốt trên Google Sheet, KHÔNG sửa BOM trong repo; chỉ sửa trên Google Sheet khi người dùng yêu cầu)
- Đồng hồ CHINT DTSU666-CT, RS485 địa chỉ 1, 9600 N81, CT 400/5 = 80.
- ESP32-CAM (đã tháo camera) + module TTL-RS485 tự đảo chiều (3,3 V) + thẻ SD. UART2: RX=GPIO13, TX=GPIO16, đã thử chạy trên mạch thật (GPIO13 là DAT3 của thẻ, phải gắn lại UART sau `SD_MMC.begin`). Board "ESP32 Dev Module", tắt PSRAM. SD qua SD_MMC 1-bit. Đèn flash GPIO4 (mức cao), LED đỏ GPIO33 (mức thấp). UART0 là cổng USB/nạp.
- Phương án dự phòng: app PC + module USB-RS485 (offline). Người dùng đã có USB-RS485, ESP32-CAM và module TTL-RS485, CHƯA có đồng hồ thật.

## 3. Kiến trúc và thư mục
| Thư mục | Nội dung |
|---|---|
| `firmware/esp32_power_logger/` | Sketch Arduino. Lõi C++11 độc lập nền tảng: `dtsu_core.h` (Modbus + DTSU666), `logger_app.h` (ghi CSV, demand 15 phút, `liveJson`), `mqtt_lite.h` (MQTT 3.1.1 tối giản). `.ino` chỉ nối phần cứng, WiFi (STA + AP cấu hình), trang chủ có QR, MQTT, và cổng Serial (`@LIVE` mỗi 2 giây, nhận `@MARK <nhãn>`). `qr_js.h` do `tools/gen_qr_header.py` sinh, không sửa tay. |
| `firmware/test/` | Test lõi trên PC: `run_tests.sh` (7478 + 64 phép kiểm), `check_ino.sh` (kiểm cú pháp .ino với thư viện giả), `e2e_mqtt.sh` (cần mosquitto), stub thư viện Arduino/ESP32. |
| `docs/index.html` | Trang web một file (GitHub Pages: nhánh hiện tại, thư mục `/docs`). Tab "Trực tiếp" (mở lên thấy ngay dữ liệu mẫu), tab "Xem file CSV" (phân tích). Kết nối: MQTT qua WebSocket bằng mã thiết bị / QR; Web Serial: từ ESP32 (`@LIVE`) hoặc đọc thẳng DTSU666 qua USB-RS485. Khối `CORE-BEGIN..END` (parse/thống kê) và `QR-BEGIN..END` (bộ tạo QR). |
| `docs/sw.js`, `manifest.webmanifest`, `icon.svg` | Cài như ứng dụng và mở khi mất mạng (lấy mạng trước, mất mạng dùng bản lưu). Phiên đọc đồng hồ qua USB lưu trong IndexedDB `vtb669`; khối `XLSX-BEGIN..END` trong `index.html` tự dựng file Excel. |
| `app/`, `main.py` | App PC (Python 3.12, customtkinter, pyserial, openpyxl): đọc Modbus trực tiếp, ghi phiên, báo cáo HTML/XLSX. |
| `tests/`, `tests_web/` | pytest cho app (kể cả bộ thử RS485), `check_parse.js`, `ui_check.py` (Playwright + mosquitto + Chrome, có giả lập Web Serial). |
| `tools/rs485_test/` | Bộ thử RS485 khi chưa có đồng hồ: ESP32-CAM giả làm DTSU666 (`dtsu_simulator`), `pc_slave.py` giả lập trên PC, hướng dẫn `HUONG_DAN_THU_RS485.md`. |

## 4. Thanh ghi DTSU666 (float32 big-endian, FC03)
Ua 0x2006, Ub 0x2008, Uc 0x200A; Ia 0x200C, Ib 0x200E, Ic 0x2010; Pt 0x2012 (Pa/b/c 0x2014/16/18); PFt 0x202A; Freq 0x2044; ImpEp 0x101E; CT 0x0006, PT 0x0007. Đơn vị phía thứ cấp: U 0,1 V, I 0,001 A, P 0,1 W, PF 0,001, Hz 0,01. Nhân CT/PT khi hiển thị. Tự dò thứ tự word bằng cách bỏ phiếu trên Ua/Ub/Uc (hợp lý trong 100..30000 đơn vị 0,1 V). Bỏ qua bản dội lại 8 byte yêu cầu (module USB-RS485 hay dội).

## 5. Kênh xem từ xa
ESP32 publish lên broker công cộng (HiveMQ `broker.hivemq.com`, hoặc EMQX `broker.emqx.io`) qua TCP 1883. Chủ đề `vtb669/<ID>/live` (retained JSON), `/online`, `/cmd` (`mark:<nhãn>`). Trang web subscribe qua `wss://…:8884/mqtt` (HiveMQ) hoặc `:8084` (EMQX). Mã thiết bị 8 ký tự ngẫu nhiên đóng vai mật khẩu: ai có mã/QR đều xem được. Broker công cộng không cam kết hoạt động và nhà vận hành thấy dữ liệu. Dữ liệu đầy đủ luôn nằm trên thẻ SD.

## 6. Cách chạy test (tất cả phải xanh trước khi commit)
```
bash firmware/test/run_tests.sh
bash firmware/test/check_ino.sh
bash firmware/test/e2e_mqtt.sh                 # cần mosquitto
node tests_web/check_parse.js                  # 282 khớp, 0 lệch
mosquitto -c <conf: tcp 1883 + websockets 9001, localhost> -d
python3 tests_web/ui_check.py                  # cần playwright + Chrome + mosquitto
xvfb-run -a python -m pytest -q                # Python 3.12 có tkinter; 92 đạt, 1 bỏ qua (bài chậm: RUN_SLOW=1)
python3 tools/gen_qr_header.py                 # sau khi đổi khối QR trong docs/index.html
```
Kết quả lần chạy cuối (2026-12-25): tất cả đạt.

## 7. Việc CHƯA làm / rủi ro (đọc kỹ)
1. Chưa biên dịch `.ino` với core ESP32 thật (mới kiểm cú pháp bằng stub). Việc đầu tiên khi có Arduino IDE: biên dịch (core 2.x và 3.x), sửa lỗi nếu có.
2. Chưa thử trên phần cứng thật: dây A/B, module TTL-RS485, broker công cộng, quét QR bằng camera, Web Serial với cổng COM thật, thẻ SD thật. Thứ tự đề xuất: (a) nạp `tools/rs485_test/dtsu_simulator` vào ESP32-CAM và cho trang web/app đọc qua USB-RS485; (b) nạp firmware logger và cho nó đọc `pc_slave.py`; (c) khi có đồng hồ thật thì đối chiếu với màn hình đồng hồ.
3. Mật khẩu AP mặc định `vtb669dopower` (`AP_PASS` trong `.ino`) nằm trong repo công khai: đổi trước khi dùng thật.
4. Repo đã để công khai theo ý người dùng. Không commit bí mật nào.
5. `app/gui.py` có sửa đổi cục bộ CHƯA commit của người dùng: đừng ghi đè hay commit hộ khi chưa hỏi. Lỗi nhỏ đã biết: ô "Demand đỉnh" bị cắt chữ ở độ rộng 1100 px trong app PC.
6. Độ chính xác: DTSU666-CT lớp 0,5S (tác dụng), cộng sai số CT (CT lớp 0,5 khoảng ±0,7% hệ thống). Lò dùng thyristor có sóng hài nên sai số có thể lớn hơn. So sánh với điện lực nên dùng kWh của đồng hồ.
7. Chưa trả lời: SD hay WiFi làm kênh chính, điện năng theo mẻ/ca, báo động, chi tiết cáp.
8. Điện lực tính theo kW hay kVA, chu kỳ 15 hay 30 phút: người dùng phải kiểm tra hợp đồng (mặc định đang là 15 phút, đổi được).

## 8. Quy ước làm việc
- Không đặt hàng, không thao tác giỏ hàng khi chưa được xác nhận rõ.
- Không đụng vào BOM trong repo; BOM chỉ sửa trên Google Sheet.
- Giữ lõi C++ độc lập nền tảng và có test; thêm tính năng thì thêm test.
- Nhánh làm việc: `claude/festive-pascal-33e0mq` (nhánh mặc định, không có `main`). GitHub Pages dùng nhánh này, thư mục `/docs`.
- WebFetch/Pages có cache: thêm `?v=N` khi kiểm tra bản mới.
