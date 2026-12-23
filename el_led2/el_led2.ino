// El hareketiyle pin kontrolü (Arduino Uno)
// Büyük harf pini açar, küçük harf kapatır:
//   A/a -> pin 3   (1 parmak)
//   B/b -> pin 4   (2 parmak)
//   C/c -> pin 5   (3 parmak)
//   D/d -> pin 6   (4 parmak)
//   E/e -> pin 7   (5 parmak)
//   F/f -> pin 13  (açık el / yumruk)

const int PINLER[] = {3, 4, 5, 6, 7, 13};
const int PIN_SAYISI = 6;

void setup() {
  for (int i = 0; i < PIN_SAYISI; i++) {
    pinMode(PINLER[i], OUTPUT);
    digitalWrite(PINLER[i], LOW);
  }
  Serial.begin(9600);
}

void loop() {
  if (Serial.available() > 0) {
    char komut = Serial.read();
    if (komut >= 'A' && komut < 'A' + PIN_SAYISI) {
      digitalWrite(PINLER[komut - 'A'], HIGH);
    } else if (komut >= 'a' && komut < 'a' + PIN_SAYISI) {
      digitalWrite(PINLER[komut - 'a'], LOW);
    }
  }
}
