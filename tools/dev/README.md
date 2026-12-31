# DevLink: làm việc với bộ đo từ xa

Đi qua máy chủ MQTT công cộng nên không cần cùng mạng, không cần cáp. Cần Node 22 trở lên.

## Làm một lần
1. `node tools/dev/devlink.mjs setup <MÃ THIẾT BỊ>` tạo khoá phát triển: `~/.vtb669-dev.json` và `firmware/esp32_power_logger/devkey.h` (cả hai không đưa lên git; mất thì phải nạp cáp lại).
2. Nạp firmware bằng cáp, board "ESP32 Dev Module", PSRAM Disabled, Partition Scheme "Minimal SPIFFS (1.9MB APP with OTA)".
3. Trước khi rời chỗ lắp: chạy `node tools/dev/devlink.mjs flash` một lần để chắc nạp từ xa chạy trên mạch thật.

## Lệnh
`status`, `info`, `get`, `set thr=120 intv=5`, `scan`, `wifi <tên> <mật khẩu>`, `log -f`, `ls`, `cat loi.log`, `rm <file>`, `rs485 010320060002`, `restart`, `time`, `flash [file.bin]`.

## An toàn khi nạp
Bản mới chỉ được giữ khi DevLink xác nhận (`flash` tự làm). Treo, khởi động lại hoặc không xác nhận trong 10 phút thì bộ đo quay về bản cũ.

## Thử không cần mạch
`fake_device.mjs` nói đúng giao thức của firmware: chạy `python tools/sim/mqtt_mini.py broker`, rồi `node tools/dev/fake_device.mjs`, và đặt `DEVLINK_BROKER=ws://127.0.0.1:9001`.
