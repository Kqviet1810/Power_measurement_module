#!/bin/bash
# Kiểm tra CÚ PHÁP file .ino bằng thư viện giả (stubs). Không thay thế việc biên dịch bằng lõi ESP32 thật.
cd "$(dirname "$0")"
for v in 2 3; do
  echo "--- lõi giả lập $v.x"
  g++ -std=gnu++11 -fsyntax-only -Wall -Wextra -Werror -x c++ -DESP_ARDUINO_VERSION_MAJOR=$v -Istubs -I../esp32_power_logger ../esp32_power_logger/esp32_power_logger.ino || exit 1
done
echo "Cú pháp .ino ổn (chỉ với bản giả của thư viện ESP32)"
