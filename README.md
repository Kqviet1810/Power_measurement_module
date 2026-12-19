# Đo công suất lò VTB-669 (DoCongSuatLo)

Phần mềm chạy trên Windows, đọc đồng hồ CHINT DTSU666 qua cáp USB-RS485, vẽ biểu đồ trực tiếp, ghi dữ liệu theo giờ và tự xuất báo cáo **HTML** (biểu đồ tương tác) + **Excel** (có biểu đồ) khi hết thời gian đo.

Một file `DoCongSuatLo.exe`, không cần cài đặt, không cần Python.

## Lấy file .exe

1. Vào GitHub repo → tab **Actions** → lần chạy "Build DoCongSuatLo.exe" mới nhất (dấu tích xanh).
2. Kéo xuống mục **Artifacts**, tải `DoCongSuatLo-exe`, giải nén ra `DoCongSuatLo.exe`.
3. Để file vào một thư mục riêng (ví dụ `D:\DoCongSuat`). Thư mục `logs` và `cai_dat.json` sẽ tự tạo cạnh file exe.

Lần đầu mở Windows có thể báo "Windows protected your PC" (file chưa ký số): bấm **More info → Run anyway**.

### Nếu Windows 11 chặn exe (Smart App Control)

File exe chưa ký số nên Smart App Control có thể chặn hẳn, không có nút "Run anyway". Có 2 cách:

1. **Chạy từ mã nguồn, không cần exe:** cài Python 3.12 (python.org, tick "Add python.exe to PATH"), giải nén mã nguồn rồi bấm đúp `chay_phan_mem.bat`. Lần đầu cần internet để cài thư viện.
2. Tắt Smart App Control: Cài đặt → Quyền riêng tư & bảo mật → Bảo mật Windows → Kiểm soát ứng dụng và trình duyệt → Cài đặt Smart App Control → Tắt. Lưu ý: tắt rồi không bật lại được nếu không cài lại Windows.

## Nối phần cứng

- Đồng hồ DTSU666: cổng RS485 A/B nối với USB-RS485 (A↔A/D+, B↔B/D−). Mặc định đồng hồ 9600, N-8-1, địa chỉ 1.
- Cài driver USB-RS485 (CH340 / FTDI / CP2102 tuỳ loại), Windows sẽ hiện thêm một cổng COM.
- 3 biến dòng CT 400/5A: **trong menu đồng hồ phải cài tỉ số CT = 80** (400÷5), nếu không công suất sẽ sai 80 lần. Mũi tên/ký hiệu P1 → hướng về phía nguồn, đúng pha, không đảo S1/S2.

## Cách dùng

1. Mở exe, chọn cổng COM, bấm **Kết nối** (hoặc tick **Chạy thử (Demo)** để xem thử không cần đồng hồ).
2. Lần đầu: **so số kW trên phần mềm với số trên màn hình đồng hồ**. Phải trùng. Nếu lệch đúng 80 lần hoặc 1/80, vào **Nâng cao** đổi tuỳ chọn "dữ liệu là phía thứ cấp".
3. Đặt **Thời gian đo** (ví dụ 8 giờ 0 phút), chu kỳ ghi (mặc định 5 giây), ngưỡng demand nếu cần, ghi tên mẻ.
4. Chọn **Hết giờ thì**: "Cho máy ngủ nếu không ai thao tác" hoặc "Không làm gì".
5. Bấm **Bắt đầu đo**. Trong lúc đo có thể bấm **Đánh dấu** để gắn nhãn giai đoạn (Gia nhiệt, Giữ nhiệt…); báo cáo sẽ chia số liệu theo từng giai đoạn.
6. Hết giờ phần mềm tự dừng, tự tạo báo cáo trong thư mục `logs\<ngày giờ>\`: `bao_cao.html`, `bao_cao.xlsx`, `du_lieu.csv`, `thong_tin.json`.

Dữ liệu được ghi từng dòng xuống ổ đĩa, nên mất điện hay tắt đột ngột vẫn còn dữ liệu. Dùng **Tạo báo cáo từ CSV…** để dựng lại báo cáo từ file `du_lieu.csv` bất kỳ.

## Giữ máy thức và tự ngủ

- Trong thời gian đo, phần mềm yêu cầu Windows **không ngủ** nhưng vẫn cho **tắt màn hình**.
- Hết giờ, nếu không ai chạm chuột/bàn phím trong số phút đã đặt (mặc định 5), hiện hộp thoại đếm ngược 60 giây rồi cho máy ngủ. Động vào máy hoặc bấm Hủy là không ngủ.
- Laptop: **cắm sạc**, và vào *Control Panel → Power Options → Choose what closing the lid does* đặt **Do nothing** (đóng nắp không làm gì), nếu không máy vẫn ngủ khi gập lại.
- Tránh để Windows Update tự khởi động lại giữa lúc đo.
- Lần đầu nên thử ngắn (ví dụ 2 phút, tắt màn hình, hết giờ xem máy có ngủ không), vì mỗi dòng máy xử lý chế độ ngủ hơi khác nhau.

## Báo cáo

- **HTML**: mở bằng trình duyệt, không cần mạng. Biểu đồ công suất + demand, dòng 3 pha, điện năng tích luỹ, hệ số công suất, điện áp. Rê chuột xem giá trị, kéo chọn để phóng to, bấm đúp để về lại. In được ra PDF (Ctrl+P).
- **Excel**: 3 sheet "Tóm tắt", "Dữ liệu", "Biểu đồ".
- **CSV** theo định dạng vùng của Windows (tiếng Việt: dấu `;` và dấu phẩy thập phân). Phần mềm tự nhận ra cả hai kiểu khi đọc lại.

## Cảnh báo tự động

Âm công suất (CT lắp ngược chiều), lệch pha lớn, hệ số công suất thấp bất thường, tần số lạ, mất kết nối (tự nối lại), khoảng trống dữ liệu, điện năng đồng hồ lệch so với tích phân công suất.

## Phát triển

```
pip install -r requirements-dev.txt
python -m pytest tests -q
python main.py            # chạy giao diện
python main.py --smoke    # chạy tự động ở chế độ demo, in SMOKE OK
pyinstaller --onefile --windowed --name DoCongSuatLo main.py
```

Đăng ký thanh ghi DTSU666 dùng trong `app/dtsu666.py` (Modbus RTU, FC03, float32 big-endian).
