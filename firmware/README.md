# Bộ đo công suất tiêu thụ (ESP32-CAM)

ESP32-CAM (đã tháo camera) đọc đồng hồ CHINT DTSU666 qua RS485 (Modbus RTU), ghi CSV mỗi ngày một file vào thẻ SD, và có trang web để xem trực tiếp trên điện thoại hoặc máy tính. File CSV mở được bằng Excel và bằng app PC trong repo này.

## Tình trạng kiểm tra (đọc trước khi lắp thật)

| Hạng mục | Đã kiểm | Chưa kiểm |
|---|---|---|
| Lõi đọc Modbus, thống kê, ghi CSV, hàng đợi, đèn báo | Chạy trên PC với đồng hồ giả: 2 giờ bình thường, mất đồng hồ, rút thẻ SD, mất điện giữa chừng, qua nửa đêm, nhiễu đường truyền, millis tràn số. Đối chiếu với code Python của app (giải mã, kWh, đổi giờ, CRC) | Chưa chạy với đồng hồ thật |
| File `.ino` (WiFi, web, SD, đèn) | Kiểm cú pháp bằng thư viện ESP32 giả | **Chưa biên dịch bằng lõi ESP32 thật, chưa nạp vào mạch** |
| Trang web `docs/index.html` | Khớp app Python 282/282 ô, thử giao diện trên Chrome | Chưa thử trên điện thoại thật |

Hai điều cần xác nhận trên đồng hồ thật: (1) dữ liệu qua RS485 là phía thứ cấp hay đã nhân CT (chỉnh ở Cài đặt, mục Nâng cao); (2) thứ tự word float (mặc định tự dò).

## Chạy thử trên PC

```
firmware/test/run_tests.sh     # lõi + mô phỏng + đối chiếu với app Python
firmware/test/check_ino.sh     # kiểm cú pháp .ino với thư viện giả
```

## Nạp vào ESP32-CAM

1. Arduino IDE, cài core **esp32 của Espressif** (2.0.17 hoặc 3.x).
2. Board: **ESP32 Dev Module**, PSRAM: **Disabled**, Partition Scheme: **Minimal SPIFFS (1.9MB APP with OTA)**. Không dùng profile "AI Thinker ESP32-CAM" vì PSRAM bật sẽ chiếm GPIO16.
3. Mở `esp32_power_logger/esp32_power_logger.ino`, nạp bằng đế ESP32-CAM-MB.
4. Thẻ SD định dạng FAT32.

## Đấu dây

| ESP32-CAM | Module TTL-RS485 |
|---|---|
| GPIO13 (ESP32 nhận) | TXD (*) |
| GPIO16 (ESP32 phát) | RXD (*) |
| 3V3 | VCC (3,3 V) |
| GND | GND |

A/B của module nối vào cổng RS485 của DTSU666 (A với A, B với B; nếu không đọc được thì đổi A/B). Đồng hồ: địa chỉ 1, 9600, 8N1, CT = 80 (400/5).

Tránh GPIO0, 1, 3, 12. (*) Một số module ghi nhãn ngược: không đọc được thì đổi chéo hai dây này. GPIO13 (chân nhận) dùng chung với chân DAT3 của thẻ SD; firmware gắn lại cổng RS485 sau mỗi lần khởi động thẻ.

## Đèn báo (dùng sẵn trên ESP32-CAM)

| Đèn | Nhịp | Ý nghĩa |
|---|---|---|
| Đỏ nhỏ | nháy 1 lần mỗi 2 giây | đang chạy |
| Đỏ nhỏ | nháy 2 lần liên tiếp | chưa có giờ thật |
| Trắng (flash) | nháy nhanh 2,5 Hz | lỗi thẻ SD (ưu tiên cao nhất) |
| Trắng | 2 xung mỗi 2 giây | mất kết nối đồng hồ |
| Trắng | nháy 1 Hz | vượt ngưỡng công suất |
| Trắng | tắt | bình thường |

Khi bật nguồn: đèn trắng sáng ngắn, đèn đỏ nháy 3 lần.

## WiFi và trang web

- Chưa vào được WiFi nào: thiết bị phát WiFi **BoDoCongSuat** (mật khẩu là mật khẩu thiết bị), trang nối WiFi tự bật; nếu không thì mở `http://192.168.4.1/`. Trang trong bộ đo chỉ để nối/đổi WiFi.
- Mọi thứ khác nằm ở web chính: số liệu, biểu đồ, file CSV, và tab **Cài đặt** (tình trạng bộ đo, ngưỡng và đồng hồ, đổi WiFi, khởi động lại, lấy file trên thẻ nhớ). Đổi WiFi mà không vào được mạng mới thì bộ đo tự quay về mạng cũ.
- Đọc đồng hồ lỗi liên tục: firmware khởi tạo lại cổng RS485; đã từng đọc được mà lỗi quá 10 phút thì tự khởi động lại.
- Nạp firmware và xem nhật ký từ xa: `tools/dev/README.md`.

## Định dạng CSV

`du_lieu_YYYY-MM-DD.csv`, UTF-8 có BOM, xuống dòng `\r\n`. 12 cột đầu giống hệt app PC: Thời gian; P (kW); Điện năng (kWh); Ia, Ib, Ic (A); Ua, Ub, Uc (V); PF; Tần số (Hz); Nhãn. Thêm 2 cột: "P TB 15 phút (kW)" và "Vượt ngưỡng". Mặc định kiểu Excel tiếng Việt (`;` và dấu phẩy thập phân), đổi được ở Cài đặt. Sự kiện (mất đồng hồ, lỗi thẻ, khởi động) ghi vào `loi.log`.

Mất điện: mỗi dòng ghi theo kiểu mở-ghi-đóng nên chỉ có thể mất dòng đang ghi. Khi chưa có giờ hoặc thẻ lỗi, tối đa 300 mẫu được giữ trong RAM và ghi bù khi có lại.


## Xem từ xa qua Internet (MQTT)

Trang xem: https://kqviet1810.github.io/Power_measurement_module/ (tab "Trực tiếp").

- Khi đã nối WiFi có Internet, ESP32 tự gửi số liệu lên máy chủ MQTT công cộng (mặc định HiveMQ, đổi được sang EMQX ở tab Cài đặt). Mở trang là thấy ngay bảng điều khiển (chạy dữ liệu mẫu cho tới khi nối thiết bị). Để nối thiết bị thật: **quét mã QR** (in ra dán lên tủ được qua nút "Mã QR" sau khi đã nối) hoặc nhập mã thiết bị. Không cần biết IP.
- Mã thiết bị gồm 8 ký tự ngẫu nhiên, tạo một lần ở lần bật đầu tiên, hiện ở trang nối WiFi của bộ đo và trên Serial Monitor. Trang nối WiFi có sẵn đường dẫn đã điền mã.
- **Mật khẩu thiết bị** đặt ở `DEVICE_PASS` trong `.ino` (hiện là `12345678`, nên đổi nếu cần kín). Đọc qua cáp USB trên trang web rồi bấm "Mã QR" để tải nhãn in sẵn mã QR và mật khẩu.
- Số liệu gửi lên máy chủ công cộng được **mã hoá** bằng mật khẩu thiết bị (`secure.h`). Người vận hành máy chủ chỉ thấy mã thiết bị và gói đã mã hoá. **Giới hạn:** máy chủ công cộng không cam kết hoạt động liên tục; ai biết mã và mật khẩu thiết bị thì cũng đổi được cài đặt, WiFi và khởi động lại bộ đo (riêng nạp firmware cần khoá phát triển); dữ liệu đầy đủ luôn nằm trong thẻ SD.
- Không có Internet thì xem qua cáp USB; dữ liệu trên thẻ lấy bằng cách rút thẻ.
- Thử kiểm: `firmware/test/run_tests.sh` (có test MQTT) và `firmware/test/e2e_mqtt.sh` (chạy với mosquitto thật). Firmware chưa được biên dịch bằng lõi ESP32 thật trong môi trường này, chỉ kiểm cú pháp bằng bản giả thư viện.
- Mất nhãn mật khẩu: cắm cáp USB, mở Serial Monitor (115200) hoặc đọc qua trang web.

## Thử dây RS485 trước khi lắp tủ

Xem `tools/rs485_test/HUONG_DAN_THU_RS485.md` (đồng hồ giả trên ESP32 và trên PC).

## Đọc qua cáp USB từ trang web (không cần Internet)

Trang web có nút **Cáp USB** (dùng Web Serial, chỉ chạy trên Chrome/Edge bản máy tính, trang mở bằng https hoặc file đã tải về). Hai cách:

Khi nối ESP32 qua cáp, trang có nút **WiFi của bộ đo** (xem tình trạng, đổi tên và mật khẩu; lệnh `@INFO`, `@WIFI` trong `usb_cmd.h`) và **Mã QR** (tải ảnh PNG để in).

1. **Từ ESP32:** cắm cáp USB (hoặc USB-TTL nối U0T/U0R) vào máy tính. Firmware gửi mỗi 2 giây một dòng `@LIVE {json}` ra cổng `Serial` 115200 (cùng nội dung với MQTT) và nhận lệnh `@MARK tên mốc` để đặt nhãn vào dòng CSV kế tiếp. Các dòng khác (log in ra Serial) được trang bỏ qua. Đóng Arduino Serial Monitor trước khi bấm chọn cổng, vì một cổng chỉ một chương trình giữ được.
2. **Đọc thẳng đồng hồ DTSU666:** nối A/B của USB-RS485 (hoặc USB-TTL cộng module TTL-RS485) vào đồng hồ. Trang tự hỏi Modbus (địa chỉ, baud, chu kỳ chọn trong hộp thoại), tự nhận thứ tự word, tính trung bình 15 phút và đỉnh, tự lưu từng dòng vào trình duyệt (mục **Phiên đo đã lưu**: tải Excel có biểu đồ, CSV đúng định dạng app PC, hoặc xem lại), giữ màn hình sáng và có thể tự dừng sau số giờ đã đặt. Vẫn nên cắm sạc, đừng gập máy và tải file về để giữ lâu dài (xóa dữ liệu trình duyệt là mất phiên đã lưu). Cách này không ghi thẻ SD.

Đã thử bằng cổng USB giả lập trong trình duyệt (cả hai cách, cả word đảo và đồng hồ không trả lời). Chưa thử với cổng COM thật.
