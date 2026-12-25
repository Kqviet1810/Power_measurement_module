// Sketch chẩn đoán: thử hai chiều chân RS485 (IO13/IO16) khi không đọc được đồng hồ. Chạy cùng tools/sim/hil_check.py --probe.
// Đèn flash tắt, dòng ra đặt mức thấp nhất vì một trong hai chiều có thể chạm chân ra của module.
// Nạp xong việc thì nạp lại firmware chính.
#include "driver/gpio.h"
void phase(char name, int rx, int tx) {
  Serial2.end();
  pinMode(13, INPUT); pinMode(16, INPUT);
  Serial2.begin(9600, SERIAL_8N1, rx, tx);
  gpio_set_drive_capability((gpio_num_t)tx, GPIO_DRIVE_CAP_0);
  delay(50);
  while (Serial2.available()) Serial2.read();
  unsigned long t0 = millis(), last = 0; String got; int n = 0;
  while (millis() - t0 < 4000) {
    if (millis() - last > 300) { last = millis(); Serial2.printf("ESP-%c\n", name); }
    while (Serial2.available()) { char c = Serial2.read(); n++; if (got.length() < 48) got += (c >= 32 && c < 127) ? c : '.'; }
  }
  Serial.printf("PHA %c (RX=%d TX=%d): nhan %d byte [%s]\n", name, rx, tx, n, got.c_str());
}
void setup() { Serial.begin(115200); pinMode(4, OUTPUT); digitalWrite(4, LOW); }
void loop() { phase('A', 16, 13); phase('B', 13, 16); }
