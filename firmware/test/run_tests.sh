#!/usr/bin/env bash
# Chạy toàn bộ kiểm thử firmware trên PC: sinh dữ liệu chuẩn từ app Python, biên dịch C++11, chạy, rồi kiểm tra file CSV bằng app Python.
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
mkdir -p build
$PY gen_golden.py
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    test_firmware.cpp -o build/test_firmware
./build/test_firmware
TZ=Asia/Ho_Chi_Minh $PY verify_outputs.py

# --- MQTT: kiểm tra mã hoá gói tin và luồng kết nối (không cần mạng)
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    test_mqtt.cpp -o build/test_mqtt
./build/test_mqtt

# --- lệnh qua cáp USB (cài WiFi)
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    -I../esp32_power_logger test_usbcmd.cpp -o build/test_usbcmd
./build/test_usbcmd

# --- mã hoá số liệu gửi qua máy chủ công cộng
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    -I../esp32_power_logger test_secure.cpp -o build/test_secure
./build/test_secure

# --- lệnh từ xa (web chính, DevLink)
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    -I../esp32_power_logger test_remote.cpp -o build/test_remote
./build/test_remote
