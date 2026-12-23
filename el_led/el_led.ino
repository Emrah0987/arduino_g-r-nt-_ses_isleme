// El hareketiyle pin 13 kontrolü (Arduino Uno)
// Bilgisayardan '1' gelirse pin 13 açılır, '0' gelirse kapanır.

const int LED_PIN = 13;

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  Serial.begin(9600);
}

void loop() {
  if (Serial.available() > 0) {
    char komut = Serial.read();
    if (komut == '1') {
      digitalWrite(LED_PIN, LOW);
    } else if (komut == '0') {
      digitalWrite(LED_PIN, HIGH);
    }
  }
}
