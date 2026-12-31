# CLAUDE.md – Bàn giao dự án Bộ đo công suất tiêu thụ

Cập nhật: 2026-12-30. Người dùng nói tiếng Việt (xưng "mình/bạn"), nhắn ngắn, hay gõ tắt, làm chủ yếu với ESP32 trong Arduino IDE trên Windows. Trả lời bằng tiếng Việt, ngắn và cụ thể. `HANDOFF.md` là bản thiết kế cũ, đã lỗi thời.

## 1. Mục tiêu và hướng đi
Đo, ghi và xem công suất tiêu thụ (dùng chung, nơi lắp đầu tiên là lò chân không VTB-669, tối đa khoảng 155 kW, 2 tủ 45 + 110 kW), đo liên tục trên 24 giờ, cảnh báo vượt ngưỡng đã xin điện lực (trung bình trượt 15 phút).

**Người dùng chỉ phát triển web (`docs/`) và firmware.** App Windows (`app/`, `main.py`) đã bỏ: đừng sửa, đừng thêm tính năng. Chưa xoá khỏi repo vì người dùng chưa xác nhận; test đối chiếu số liệu web và firmware đang dùng code Python của app làm chuẩn, muốn xoá phải viết lại phần đó.

Mã nội bộ còn tên cũ (`vtb669/` trên MQTT, khóa localStorage, IndexedDB, tên exe `DoCongSuatLo`): giữ nguyên để tương thích.

## 2. Phần cứng
- ESP32-CAM (đã tháo camera, đế ESP32-CAM-MB CH340) + module TTL-RS485 tự đảo chiều 3,3 V + thẻ SD. Đồng hồ CHINT DTSU666-CT, địa chỉ 1, 9600 N81, CT 400/5 = 80. Người dùng CHƯA có đồng hồ thật.
- **RS485: ESP32 nhận ở IO13, phát ở IO16** (đã chạy trên mạch thật). Module của người dùng ghi nhãn ngược: IO13 nối chân "RXD", IO16 nối chân "TXD". Người dùng đã hàn, đừng bảo hàn lại, đừng đảo chân theo nhãn.
- IO13 cũng là DAT3 của khe thẻ: `SD_MMC.begin` 1-bit ép chân này lên cao, nên firmware gọi `rs485Begin()` sau mỗi lần khởi động thẻ. Đừng bỏ.
- Board "ESP32 Dev Module", tắt PSRAM (IO16). Đèn flash IO4, LED đỏ IO33 (mức thấp). UART0 là cổng USB.
- BOM chốt trên Google Sheet: không sửa trong repo; không đặt hàng khi chưa được xác nhận.

## 3. Thư mục
| Đường dẫn | Nội dung |
|---|---|
| `firmware/esp32_power_logger/` | Sketch. Lõi C++11 có test: `dtsu_core.h`, `logger_app.h`, `mqtt_lite.h`, `usb_cmd.h`, `remote_core.h`. |
| `firmware/test/` | `run_tests.sh`, `check_ino.sh` (thư viện giả trong `stubs/`: gọi hàm Arduino mới thì thêm vào stub), `e2e_mqtt.sh`. |
| `docs/` | Trang web một file `index.html` (GitHub Pages), `sw.js` (mở khi mất mạng), manifest, icon. Khối `CORE`, `QR`, `XLSX` đánh dấu bằng chú thích BEGIN/END. |
| `tests_web/` | `ui_check.py` (Playwright), `check_parse.js`. |
| `tools/sim/` | Mô phỏng và thử phần cứng, xem `tools/sim/README.md`. |
| `tools/dev/` | DevLink, thư viện giao thức `lib.mjs`, bộ đo giả `fake_device.mjs`. |
| `tools/rs485_test/` | Đồng hồ giả: `pc_slave.py` (trên PC), `dtsu_simulator` (trên ESP32). |

Web có: xem trực tiếp qua MQTT (mã thiết bị / QR), qua cáp USB (Web Serial trên máy tính, WebUSB trên Android), đọc thẳng đồng hồ; phiên đo tự lưu (IndexedDB), giữ màn hình, tự dừng, Excel có biểu đồ; sửa ngưỡng ngay trên trang; cài WiFi qua cáp; tải ảnh QR.

## 4. Giao thức
- Cổng USB 115200: ESP32 gửi `@LIVE {json}` mỗi 2 giây. Nhận `@MARK <nhãn>`, `@INFO` (trả `@NET {...}`), `@WIFI <hex tên> <hex mật khẩu>` (`-` là rỗng; trả `@WIFIOK` hoặc `@WIFIERR ...` rồi khởi động lại).
- WiFi: chưa nối được mạng thì phát `BoDoCongSuat` (`http://192.168.4.1/config`); nối được thì không phát nữa, cài đặt tại `http://<IP>/config`. Chỉ 2,4 GHz. Mật khẩu WiFi không được gửi qua MQTT công cộng.
- Lệnh từ xa: `vtb669/<ID>/req|res`, mã hoá, có chống phát lại (`remote_core.h`; phía web trong `docs/index.html` mục "lệnh tới bộ đo"; DevLink `tools/dev/`). Mật khẩu thiết bị cho quyền cài đặt/WiFi/khởi động lại/đọc file; khoá phát triển (`devkey.h`, gitignore) thêm nạp firmware. Web chính có tab Cài đặt; trang trong bộ đo chỉ còn nối WiFi.
- Board dùng Partition Scheme `min_spiffs`. Nạp từ xa: `node tools/dev/devlink.mjs flash` (tự xác nhận; không xác nhận thì quay về bản cũ). Đọc kỹ `tools/dev/README.md`.
- MQTT: broker công cộng HiveMQ/EMQX, `vtb669/<ID>/live|online|req|res`. `live` được mã hoá bằng mật khẩu thiết bị (`firmware/esp32_power_logger/secure.h`, web khối `SEC`, véc-tơ chung trong `tests_web/check_secure.js`). Web vẫn đọc được gói không mã hoá của firmware cũ cho tới khi đã từng giải mã được gói của bộ đó. Không ghi mã hay mật khẩu thật vào repo.
- Mật khẩu thiết bị (`DEVICE_PASS` trong `.ino`, `@NET.pass`) cũng là mật khẩu WiFi `BoDoCongSuat`. Người dùng chọn `12345678` cho đơn giản (2026-12-29), đã được báo là ai đoán được thì đọc được số liệu.
- DTSU666 (float32 big-endian, FC03): Ua/b/c 0x2006.., Ia/b/c 0x200C.., Pt 0x2012, PFt 0x202A, Freq 0x2044, ImpEp 0x101E, CT 0x0006, PT 0x0007. Đơn vị thứ cấp 0,1 V; 0,001 A; 0,1 W; 0,001; 0,01 Hz.

- Trang trong bộ đo nằm ở `firmware/esp32_power_logger/pages.h`. Khi phát WiFi riêng có cổng tự bật (DNSServer): mọi địa chỉ lạ chuyển về `/config`; `/api/scan` liệt kê WiFi. Chưa thử cổng tự bật trên điện thoại thật. Đã thử trên mạch thật ngày 2026-12-29: nối WiFi xưởng, mở `/`, `/config` (quét được WiFi), `/files`; xem từ xa qua HiveMQ với gói mã hoá hiện đúng trên trang Pages.
- Giao diện điện thoại (web và trang trong bộ đo) không được cuộn cả trang; `ui_check.py` kiểm tab Trực tiếp và Biểu đồ.

## 5. Kiểm tra trước khi commit
```
bash firmware/test/run_tests.sh       # cần g++, python3, openpyxl
bash firmware/test/check_ino.sh
node tests_web/check_parse.js         # 282 khớp, 0 lệch
node tests_web/check_secure.js        # web giải đúng gói của secure.h
python tests_web/ui_check.py
python -m pytest tests -q             # Windows bỏ qua các bài cần pty
```
Trên máy Windows của người dùng: C++ chạy trong WSL (chạy trên bản sao; file .sh có thể bị CRLF), `python3` không có (đặt biến `PYTHON`), biên dịch bằng `arduino-cli.exe` đi kèm Arduino IDE với `--fqbn esp32:esp32:esp32:PSRAM=disabled`. CI GitHub chạy Windows và có `g++`.

## 6. Cách làm việc người dùng muốn
- Đổi giao diện web: cho xem thử trên máy trước (`tools/sim/preview.py`), **chỉ commit/push khi người dùng bảo**. Push là GitHub Pages đổi ngay.
- Nhánh `claude/festive-pascal-33e0mq` (mặc định, không có `main`), Pages lấy từ `/docs`. Thêm `?v=N` để tránh cache.
- Đèn flash chói: nếu người dùng muốn tắt khi thử trên bàn, làm trên bản sao sketch (cho `BoardLeds::white` và đoạn tự kiểm tra trong `setup()` luôn ghi LOW), không commit. Mạch hiện nạp bản **bật đèn** (người dùng yêu cầu ngày 2026-12-29).
- Trước khi nạp code: đóng tab web đang nối cáp và Serial Monitor (cổng bị giữ). Số cổng thay đổi giữa các lần cắm: dùng `esptool chip-id` để biết cổng nào là ESP32.

## 7. Đã thử thật / chưa thử
2026-12-29: firmware có mật khẩu và mã hoá đã biên dịch (core 3.3.11) và nạp lên mạch, khởi động được, `@INFO` trả mật khẩu. **Chưa thử trên mạch:** gửi số liệu mã hoá qua broker (mạch không nối được WiFi ở lần khởi động này, rơi về chế độ AP).

Giao diện điện thoại người dùng đã chốt hướng: một màn hình, mỗi số một ô màu nhạt, đồng hồ kim gọn, không gradient, nền sáng; đã bảo bỏ đánh dấu mốc, khung trợ giúp và chân trang.

Đã thử trên mạch: biên dịch core 3.3.11, nạp, RS485 hai chiều với đồng hồ giả (hàng trăm khung, 0 lỗi), thẻ SD nhận, `@INFO`.

Chưa thử: đồng hồ thật (đối chiếu số kW, CT), ghi file SD dài ngày, đọc cáp USB trên điện thoại Android thật, quét QR in ra, ẩn tab lâu khi đo, lệnh `@WIFI` trên mạch thật, xem từ xa qua broker, core 2.x.

WiFi: người dùng báo đã nối được, nhưng lần khởi động kiểm sau đó ESP32 không nối kịp trong 15 giây (log có `sta is connecting, cannot set config`, rơi về chế độ AP, chưa có giờ nên chưa ghi thẻ). Nên kiểm lại bằng `@INFO`; nếu lặp lại, xem `startWifi()`.

## 8. Rủi ro và việc treo
- Module USB-RS485 của người dùng đã tự ngắt hai lần (`Access is denied` khi đang đọc): nghi cáp/cổng USB.
- 2026-12-30: firmware DevLink/tab Cài đặt đã biên dịch, test trên PC và qua HiveMQ với bộ đo giả; CHƯA nạp lên mạch thật (mạch đang ở xưởng, chờ nạp cáp một lần). Mạch đang chạy bản cũ từng ngừng đọc đồng hồ sau khoảng 20 phút, chưa rõ nguyên nhân; bản mới tự khởi tạo lại RS485 và khởi động lại sau 10 phút lỗi.
- Mật khẩu `12345678` giờ cho cả quyền đổi WiFi/khởi động lại qua broker công cộng.
- Repo công khai: không commit bí mật, tên WiFi nhà xưởng, mã thiết bị.
- Hợp đồng điện lực tính kW hay kVA, chu kỳ 15 hay 30 phút: chưa rõ (mặc định 15).
- Độ chính xác phụ thuộc CT và sóng hài thyristor; đối chiếu điện lực nên dùng kWh của đồng hồ.
