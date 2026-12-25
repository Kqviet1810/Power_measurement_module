// Đồng hồ DTSU666 GIẢ chạy trên ESP32-CAM: để thử dây A/B và app PC (qua module USB-RS485) khi chưa có đồng hồ thật.
//
// Đấu dây (giống firmware chính): GPIO13 = chân nhận, GPIO16 = chân phát (nhãn TXD/RXD trên một số module ghi ngược), nguồn module 3,3 V.
// Module TTL-RS485 phải loại TỰ ĐẢO CHIỀU (không có chân DE/RE rời). Nếu module có DE/RE rời, nối DE và RE với nhau rồi nối vào GPIO2
// (sửa PIN_DE bên dưới).
// Board: "ESP32 Dev Module", PSRAM: Disabled. Mở Serial Monitor 115200 để xem số yêu cầu đã trả lời.
// Cài đặt trong app PC: cổng COM của module USB-RS485, 9600, 8N1, địa chỉ 1.
#include <Arduino.h>

#include "dtsu_slave.h"

static const int PIN_RS485_RX = 13;
static const int PIN_RS485_TX = 16;
static const int PIN_DE = -1;  // -1 = module tự đảo chiều
static const int PIN_FLASH_LED = 4;
static const uint32_t BAUD = 9600;

static dtslave::Meter meter;
static dtslave::Framer framer(1);
static uint32_t lastPrint = 0, ledOffAt = 0;

void setup() {
  Serial.begin(115200);
  pinMode(PIN_FLASH_LED, OUTPUT);
  digitalWrite(PIN_FLASH_LED, LOW);
  if (PIN_DE >= 0) {
    pinMode(PIN_DE, OUTPUT);
    digitalWrite(PIN_DE, LOW);
  }
  Serial2.setRxBufferSize(256);
  Serial2.begin(BAUD, SERIAL_8N1, PIN_RS485_RX, PIN_RS485_TX);
  Serial.println("Đồng hồ DTSU666 giả: địa chỉ 1, 9600 8N1, CT=80. Công suất dao động 10..110 kW, chu kỳ 120 s.");
}

void loop() {
  uint32_t now = millis();
  while (Serial2.available()) {
    int b = Serial2.read();
    if (b < 0) break;
    if (framer.feed((uint8_t)b, millis())) {
      uint8_t out[5 + 2 * 60];
      size_t n = meter.answer(framer.frame(), millis(), out, sizeof out);
      if (n) {
        if (PIN_DE >= 0) digitalWrite(PIN_DE, HIGH);
        Serial2.write(out, n);
        Serial2.flush();
        if (PIN_DE >= 0) digitalWrite(PIN_DE, LOW);
        digitalWrite(PIN_FLASH_LED, HIGH);
        ledOffAt = millis() + 30;
      }
    }
  }
  if (ledOffAt && (int32_t)(now - ledOffAt) >= 0) {
    digitalWrite(PIN_FLASH_LED, LOW);
    ledOffAt = 0;
  }
  if (now - lastPrint > 5000) {
    lastPrint = now;
    Serial.printf("P=%.1f kW  kWh=%.2f  nhận %u yêu cầu, đã trả lời %u\n", dtslave::Meter::powerKw(now), meter.kwh,
                  (unsigned)meter.requests, (unsigned)meter.responses);
  }
}
