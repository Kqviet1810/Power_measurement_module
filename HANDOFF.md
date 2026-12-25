> **Đã lỗi thời (bản giai đoạn thiết kế).** Bản bàn giao hiện hành là `CLAUDE.md`.

# HANDOFF – Dự án đo công suất lò chân không VTB-669 (ESP32 + Arduino IDE)

Tài liệu tổng hợp để Claude trên PC tiếp quản. Ngày: 2026-12-17.
Trạng thái: **mới ở giai đoạn thiết kế/chọn thiết bị. Chưa có code nào được viết. Chưa mua gì.**

## 1. Mục tiêu của người dùng
- Đo và lưu biểu đồ công suất suốt chu trình hoạt động của lò chân không VTB-669 (cấp điện từ 2 tủ: 45 kW + 110 kW, tối đa khoảng 155 kW, dòng tham chiếu khoảng 275 A).
- Theo dõi liên tục **hơn 24 giờ**, xuất file Excel và biểu đồ.
- Mục đích chính: biết có **quá tải so với công suất xin điện lực** hay không.
- Xem được trên **điện thoại**, không phải cắm máy tính liên tục. Ưu tiên **lưu trên cloud** cho dễ quản lý.
- Ràng buộc: thiết bị **dễ mua trên Shopee, giá rẻ, nhưng đủ chức năng an toàn**.
- Người dùng làm việc chủ yếu với **ESP32 trong Arduino IDE**. Trả lời bằng **tiếng Việt**.

## 2. Phương án ChatGPT đề xuất ban đầu (người dùng dán vào)
CHINT DTSU666-CT + 3 CT 400/5A + USB-RS485 cách ly + máy tính Windows + QModMaster/Node-RED. Tổng khoảng 1,9–2,9 triệu.
Nhận xét: phần cứng đo ổn, nhưng cần máy tính chạy 24/7 và không xem được trên điện thoại.

## 3. Kiến trúc đã đề xuất (thay máy tính bằng ESP32)
```
3 CT 400/5A -> CHINT DTSU666-CT -> RS485 -> module TTL-RS485 (ưu tiên cách ly) -> ESP32 -> WiFi -> Google Sheets (+ Blynk tùy chọn)
                                                                                  \-> thẻ SD (dự phòng, tùy chọn)
```
- Đồng hồ đặt ở **nguồn tổng**, đo toàn bộ 2 tủ, không cần sửa chương trình PLC.
- **Lưu cloud chính: Google Sheets** (ESP32 gửi qua Google Apps Script). Có sẵn biểu đồ, xuất Excel, xem bằng app Google Sheets trên điện thoại.
- Dashboard thời gian thực trên điện thoại: Blynk hoặc ThingSpeak là tùy chọn, bắt đầu chỉ với Sheets cũng đủ. Giới hạn gói miễn phí cần kiểm tra lại.
- ESP32 lấy mẫu khoảng 5 s, **gửi gộp 30–60 s một lần** để tránh giới hạn Apps Script.

## 4. Chức năng firmware dự kiến
- Đọc DTSU666 qua Modbus RTU (thư viện ModbusMaster, UART2 ESP32).
- Ghi: kW, kVA, kvar, PF, V, A từng pha, kWh/kvarh.
- Tính **công suất trung bình trượt 15 phút** (hoặc 30 phút, theo chu kỳ tính của điện lực), so với ngưỡng đã xin, và gắn cờ cảnh báo vào Sheets.
- Watchdog, tự kết nối lại WiFi, đồng bộ giờ NTP, đệm dữ liệu khi mất mạng (RAM hoặc SD).
- Kèm: mã Google Apps Script nhận dữ liệu + hướng dẫn tạo biểu đồ, sơ đồ đấu nối ESP32–RS485.

## 5. Lưu ý kỹ thuật CHƯA kiểm chứng (phải xác nhận bằng tài liệu hãng)
- Địa chỉ thanh ghi Modbus, đơn vị công suất, tốc độ baud, địa chỉ slave, parity mặc định của DTSU666. Dữ liệu là float32. Nên thử trước bằng QModMaster hoặc tương đương. **Không đoán**.
- Cổng RS485 của DTSU666 có cách ly với mạch đo hay không: xem datasheet.
- DTSU666 là loại đo **3 pha 4 dây**: cần dây trung tính ở nguồn tổng.
- Cài tỷ số CT trong đồng hồ (400/5 thì đặt 80).
- Điện lực tính theo kW, kVA hay cosφ, và chu kỳ 15 hay 30 phút: người dùng cần kiểm tra hợp đồng.

## 6. Danh sách mua rút gọn (giá ước tính, chưa kiểm tra trên Shopee)
| Món | Từ khóa Shopee | SL | Ước tính |
|---|---|---|---|
| CHINT DTSU666 bản 1.5(6)A (dùng CT x/5A) | `Chint DTSU666 CT 3 pha RS485` | 1 | 0,8–1,0 triệu |
| CT 400/5A class 0.5 (kín nếu cắt được dây, mở nếu lắp khi lò chạy) | `biến dòng 400/5A EMIC` | 3 | 0,4–0,9 triệu |
| ESP32 DevKit V1 | `ESP32 DevKit V1 ESP-WROOM-32` | 1 | ~100k |
| Module TTL-RS485 tự đảo chiều (ưu tiên cách ly) | `module RS485 TTL tự động đảo chiều` | 1 | 25k / 100–150k |
| Nguồn 5V (Hi-Link HLK-5M05 hoặc adapter hãng) | `HLK-5M05` | 1 | 60–100k |
| Cầu chì 2A + đế 10x38 (hoặc MCB 3P 2A) bảo vệ mạch đo áp | `đế cầu chì 10x38` | 3 | 80–200k |
| Cầu đấu ngắn mạch thứ cấp CT | `cầu đấu thử nghiệm CT` | 1 | 50–150k |
| Cáp RS485 chống nhiễu | `cáp RVVP 2x0.75` | 5–10 m | ~50k |
| Hộp nhựa kín IP65 | `hộp điện nhựa IP65` | 1 | 80–150k |
| Thẻ SD + module (tùy chọn) | `module SD` | 1 | ~100k |

Tổng khoảng 1,7–2,8 triệu. **Không cắt giảm** các món an toàn: CT đúng loại 5A (không dùng SCT-013), cầu chì mạch áp, cầu đấu ngắn mạch CT, nguồn có chứng nhận, hộp kín, thợ điện có chuyên môn lắp. Không bao giờ để hở mạch thứ cấp CT khi có tải.
Đã loại PZEM-016 (1 pha, CT tối đa 100 A).

## 7. Đánh giá listing Shopee người dùng gửi (ảnh chụp màn hình)
Listing "CHINT DDSU666 DTSU666 80A ... Modbus RS485", biến thể **DTSU 3CT300A**, giá khoảng **2.894.448 đ**, kèm 3 CT 24-hole (split-core) 300/5A, đồng hồ nhãn 3×1.5(6)A.
Kết luận: **dùng được về kỹ thuật nhưng khuyên KHÔNG chọn biến thể này.**
- CT 300/5A quá sát dòng lò (khoảng 262–275 A, tức 87–92% định mức). Khi quá tải, CT bão hòa và đo thấp hơn thực tế, đúng lúc cần nhất.
- Giá 2,89 triệu cao hơn mua rời (đồng hồ khoảng 0,8–1,0 triệu + 3 CT 400/5A).
- Lỗ CT 24 mm có thể không lọt cáp 95–150 mm² hoặc thanh cái; cần đo đường kính cáp.
- Không rõ class CT; "Đã bán 0" trong khi có 43 đánh giá.
- Tránh biến thể "DDSU" (1 pha) và "DTSU666 80A" (đo trực tiếp).
- Đề xuất: chọn biến thể **"DTSU666 1,5 (6)"** (không kèm CT) và mua riêng 3 CT 400/5A. Chỉ chấp nhận bản 300A nếu dòng đỉnh thực tế dưới khoảng 240 A (kiểm tra bằng ampe kìm ở tủ nguồn tổng).
- Người dùng có thể gửi ảnh listing CT 400/5A để đối chiếu tiếp.

## 8. Việc đang chờ người dùng trả lời
1. Ngưỡng công suất xin điện lực (kW hoặc kVA).
2. Chu kỳ tính của điện lực: 15 hay 30 phút.
3. Cần dashboard thời gian thực riêng trên điện thoại (Blynk/ThingSpeak) hay chỉ Google Sheets.
4. Đường kính cáp thực tế mỗi pha và nguồn tổng có dây trung tính không.
5. Người dùng xác nhận danh sách mua (mục 6) trước khi bắt đầu viết code.

## 9. Bước tiếp theo cho Claude
1. Chốt các câu hỏi ở mục 8.
2. Viết trong repo: sketch Arduino cho ESP32 (đọc DTSU666, trung bình trượt, cảnh báo, gửi gộp lên Sheets), Google Apps Script, hướng dẫn tạo biểu đồ/xuất Excel, sơ đồ đấu nối, README an toàn.
3. Kiểm chứng thanh ghi Modbus theo tài liệu DTSU666 bằng nguồn đáng tin; không đoán giá trị.

## 10. Trạng thái repo
Repo `kqviet1810/power_measurement_module`, nhánh phát triển `claude/festive-pascal-33e0mq`. Chỉ có file này, chưa commit.
