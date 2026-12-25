# Thử dây RS485 bằng USB-RS485 + ESP32-CAM (chưa cần đồng hồ thật)

Mục đích: chứng minh cả hai chiều chạy được qua dây A/B trước khi lắp vào tủ điện.

| Thử | PC làm gì | ESP32-CAM làm gì |
|---|---|---|
| **Thử 1: app PC** | App PC đọc như đọc đồng hồ thật | Chạy sketch `dtsu_simulator` (đồng hồ giả) |
| **Thử 2: firmware ghi công suất** | Chạy `chay_dong_ho_gia_tren_pc.bat` (đồng hồ giả) | Chạy firmware chính `esp32_power_logger`, ghi CSV vào thẻ SD |

## Đấu dây (cả hai thử giống nhau)
- A của USB-RS485 nối A của module TTL-RS485, B nối B. Nối thêm GND hai bên nếu có chân GND (không bắt buộc với dây ngắn).
- Module TTL-RS485: nguồn **3,3 V**, TXD vào **GPIO13**, RXD vào **GPIO16** (module nào ghi nhãn ngược thì đổi chéo) (giống firmware chính). Phải là loại tự đảo chiều (không có chân DE/RE rời).
- Dây ngắn dưới 2 m thì không cần điện trở 120 Ω. Chạy lần đầu nếu lỗi CRC thì thử đảo A và B.
- Không nối nguồn 5 V vào chân TTL của ESP32.

## Thử 1: app PC đọc ESP32 giả làm đồng hồ
1. Arduino IDE: mở `tools/rs485_test/dtsu_simulator/dtsu_simulator.ino`, board "ESP32 Dev Module", PSRAM Disabled, nạp.
2. Serial Monitor 115200 sẽ in `P=.. kW ... nhận N yêu cầu, đã trả lời N`.
3. Mở app PC, chọn cổng COM của USB-RS485, 9600, địa chỉ 1, bấm Kết nối rồi Bắt đầu đo.
4. Đạt khi: app hiện P dao động 10 đến 110 kW (chu kỳ 2 phút), dòng khoảng 160 A mỗi pha ở 110 kW, tần số 50,02 Hz, PF 0,960, CT = 80, và số "đã trả lời" trên Serial Monitor tăng đều. Đèn flash trắng chớp mỗi lần trả lời.

## Thử 2: ESP32 đọc đồng hồ giả trên PC
1. Nạp firmware chính `firmware/esp32_power_logger/esp32_power_logger.ino` (gắn thẻ SD FAT32).
2. Đóng app PC và mọi chương trình đang dùng cổng COM. Chạy `chay_dong_ho_gia_tren_pc.bat` trong thư mục này, nhập số COM. Cần Python và pyserial (file .bat tự cài pyserial).
3. Mở Serial Monitor 115200 của ESP32: dòng trạng thái in `P=.. kW I=.. A U=.. V` khớp với dòng `P=.. kW` mà cửa sổ PC đang in.
4. Đạt khi: đèn đỏ nhỏ trên ESP32 nháy kiểu "đang chạy bình thường", sau vài phút thẻ SD có file CSV của ngày, mở bằng app PC hoặc Excel thấy công suất dao động. Để thử cảnh báo, đặt ngưỡng 100 kW ở trang Cài đặt: công suất trung bình 15 phút sẽ chạm ngưỡng ở một số chu kỳ.
5. Thử rút một sợi dây A hoặc B vài giây: ESP32 báo lỗi đọc rồi tự đọc lại khi cắm lại, CSV tiếp tục ghi.

## Nếu lỗi
| Triệu chứng | Nguyên nhân thường gặp |
|---|---|
| Không có phản hồi | Sai cổng COM; A/B đảo; module TTL-RS485 cần 3,3 V; baud khác 9600 |
| Sai CRC | A/B lỏng hoặc đảo; để dây xa nguồn xung; thử thêm GND |
| App báo "Dữ liệu đọc được không hợp lệ" | Báo cáo lại số liệu hiển thị, đây là điều test cần bắt |
| Cổng COM bị chiếm | Đóng app PC, Arduino Serial Monitor hoặc cửa sổ đồng hồ giả khác |

## Cái gì đã được kiểm tra, cái gì chưa
Đã kiểm tra trên máy chủ: đồng hồ giả (cả bản Python và bản C++ của ESP32) cho kết quả khớp nhau đến 0,01%, app PC đọc được cả hai, lõi firmware thật đọc được đồng hồ giả qua cổng nối tiếp ảo (`pytest tests/test_rs485_kit.py`).
**Chưa kiểm tra trên phần cứng thật:** dây A/B, module TTL-RS485 thật, timing tự đảo chiều, sketch chưa được biên dịch bằng lõi ESP32 thật (mới chỉ kiểm cú pháp). Đó chính là việc buổi thử này làm.
