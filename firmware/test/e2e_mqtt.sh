#!/usr/bin/env bash
# Chạy thử đầu-cuối với máy chủ MQTT thật cục bộ (cần mosquitto và mosquitto-clients): thiết bị giả gửi số liệu, nhận lệnh đánh dấu mốc.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build /tmp/e2e_sd && rm -rf /tmp/e2e_sd/*
g++ -std=gnu++11 -O1 -g -Wall -Wextra -Werror e2e_publisher.cpp -o build/e2e_publisher
CONF=$(mktemp); printf 'listener 18830 127.0.0.1\nallow_anonymous true\n' > "$CONF"
mosquitto -c "$CONF" >/dev/null 2>&1 & MQ=$!
trap 'kill $MQ 2>/dev/null; rm -f "$CONF"' EXIT
sleep 1
mosquitto_sub -h 127.0.0.1 -p 18830 -t 'vtb669/E2ETEST1/#' -v -W 12 > build/e2e_sub.txt &
SUB=$!
sleep 1
( sleep 5; mosquitto_pub -h 127.0.0.1 -p 18830 -t vtb669/E2ETEST1/cmd -m 'mark:Giu nhiet 1200' ) &
./build/e2e_publisher 127.0.0.1 18830 E2ETEST1 8 /tmp/e2e_sd
wait $SUB || true
grep -q 'vtb669/E2ETEST1/online online' build/e2e_sub.txt && grep -q 'vtb669/E2ETEST1/live {' build/e2e_sub.txt
grep -rq 'Giu nhiet 1200' /tmp/e2e_sd
echo "E2E MQTT: đạt"
