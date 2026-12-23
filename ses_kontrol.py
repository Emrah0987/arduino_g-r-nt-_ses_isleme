"""
Sesle Arduino pin kontrolü
  "bir açıl"  -> pin 3 açılır      "bir kapan" -> pin 3 kapanır
  1->pin 3, 2->pin 4, 3->pin 5, 4->pin 6, 5->pin 7
  "aç" ve "kapat" da kabul edilir.
Çıkış: pencere seçiliyken q veya ESC

Kurulum: pip install vosk sounddevice pyserial opencv-python
- Arduino'da el_led.ino yüklü olmalı.
- İlk çalıştırmada Türkçe ses modeli (~35 MB) bir kez indirilir; sonra internet gerekmez.
"""
print ("Sesle Arduino pin kontrolü\n")
import json
import queue
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

import cv2
import numpy as np
import serial
import sounddevice as sd
from serial.tools import list_ports
from vosk import KaldiRecognizer, Model, SetLogLevel


ORNEKLEME = 16000
SAYILAR = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5}
ACMA = ("açıl", "aç")
KAPAMA = ("kapan", "kapat")
PENCERE = "Ses Kontrol (cikis: q)"
ARDUINO_PORT = None    # None: otomatik bulur. Bulamazsa elle yazın, örn. "COM3"

# Arduino ve klonlarında kullanılan USB çiplerinin üretici kodları
ARDUINO_USB = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}

# Renkler (BGR)
YESIL = (0, 200, 0)
GRI = (130, 130, 130)
BEYAZ = (255, 255, 255)


MODEL_ADI = "vosk-model-small-tr-0.3"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_ADI}.zip"
MODEL_KLASORU = Path.home() / ".cache" / "vosk"


def model_koku(klasor):
    """Klasörün altında Vosk modelinin kök klasörünü arar (conf/model.conf veya am/final.mdl)."""
    for dosya in sorted(klasor.rglob("*"), key=lambda p: len(p.parts)):
        if dosya.name == "model.conf" and dosya.parent.name == "conf":
            return dosya.parent.parent
        if dosya.name == "final.mdl":
            return dosya.parent.parent if dosya.parent.name == "am" else dosya.parent
    return None


def modeli_hazirla():
    """Türkçe ses modelini ilk çalıştırmada indirip açar, klasör yolunu döndürür."""
    model = MODEL_KLASORU / MODEL_ADI
    if model.is_dir() and model_koku(model) == model:
        return str(model)

    MODEL_KLASORU.mkdir(parents=True, exist_ok=True)
    acilan = MODEL_KLASORU / "_acilan"
    (MODEL_KLASORU / f"{MODEL_ADI}.zip").unlink(missing_ok=True)  # Önceki yarım indirme
    shutil.rmtree(model, ignore_errors=True)
    shutil.rmtree(acilan, ignore_errors=True)

    print("Türkçe ses modeli indiriliyor (~35 MB, yalnızca ilk seferde)...")
    gecici = MODEL_KLASORU / f"{MODEL_ADI}.indiriliyor"
    urllib.request.urlretrieve(MODEL_URL, gecici)
    try:
        with zipfile.ZipFile(gecici) as arsiv:
            arsiv.extractall(acilan)
    except zipfile.BadZipFile:
        raise SystemExit("İndirilen model bozuk. İnternet bağlantınızı kontrol edip tekrar deneyin.")
    finally:
        gecici.unlink(missing_ok=True)

    kok = model_koku(acilan)
    if kok is None:
        icerik = ", ".join(sorted(str(p.relative_to(acilan)) for p in acilan.rglob("*"))[:15])
        raise SystemExit(f"Zip içinde model bulunamadı. İçerik: {icerik or 'boş'}")
    shutil.move(str(kok), str(model))
    shutil.rmtree(acilan, ignore_errors=True)
    print("Model hazır.")
    return str(model)


class Arduino:
    """Pinleri seri port üzerinden açıp kapatır. Kart yoksa program kartsız çalışır."""

    # Büyük harf açar, küçük harf kapatır (el_led.ino ile aynı olmalı)
    HARFLER = {3: "A", 4: "B", 5: "C", 6: "D", 7: "E", 13: "F"}

    def __init__(self):
        self.baglanti = None
        self.durum = dict.fromkeys(self.HARFLER, False)  # Kart açılışta tüm pinleri kapatır
        port = ARDUINO_PORT or next(
            (p.device for p in list_ports.comports() if p.vid in ARDUINO_USB), None
        )
        if port is None:
            print("Arduino bulunamadı, kartsız devam ediliyor.")
            return
        try:
            self.baglanti = serial.Serial(port, 9600, timeout=1, write_timeout=1)
        except serial.SerialException as hata:
            print(f"{port} açılamadı, kartsız devam ediliyor: {hata}")
            return
        time.sleep(2)  # Uno, port açılınca yeniden başlar
        print(f"Arduino bağlandı: {port}")

    def pin(self, no, acik):
        """Yalnızca durum değiştiğinde komut gönderir."""
        if self.baglanti is None or acik == self.durum[no]:
            return
        harf = self.HARFLER[no]
        try:
            self.baglanti.write((harf if acik else harf.lower()).encode())
            self.durum[no] = acik
        except serial.SerialException as hata:
            print(f"Arduino bağlantısı koptu: {hata}")
            self.baglanti.close()
            self.baglanti = None

    def kapat(self):
        for no in self.HARFLER:
            self.pin(no, False)
        if self.baglanti is not None:
            self.baglanti.flush()
            self.baglanti.close()


def komutu_coz(metin):
    """'iki açıl' -> (2, True), 'üç kapan' -> (3, False). Anlaşılmazsa None."""
    kelimeler = metin.lower().split()
    sayi = next(
        (SAYILAR.get(k) or (int(k) if k in ("1", "2", "3", "4", "5") else None)
         for k in kelimeler if k in SAYILAR or k in ("1", "2", "3", "4", "5")),
        None,
    )
    if any(k in ACMA for k in kelimeler):
        durum = True
    elif any(k in KAPAMA for k in kelimeler):
        durum = False
    else:
        return None
    return (sayi, durum) if sayi else None


def ascii_yap(metin):
    """OpenCV Türkçe harfleri yazamadığı için sadeleştirir."""
    return metin.translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU"))


def ekrani_ciz(acik, son_metin, son_sayi):
    kare = np.full((230, 560, 3), 30, np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    boy, ara, x, y = 80, 15, 20, 30
    for sayi in range(1, 6):
        cv2.rectangle(kare, (x, y), (x + boy, y + boy), (60, 60, 60), -1)
        if sayi == son_sayi:
            cv2.rectangle(kare, (x, y), (x + boy, y + boy), BEYAZ, 3)
        (gen, yuk), _ = cv2.getTextSize(str(sayi), font, 2, 5)
        renk = YESIL if acik[sayi - 1] else GRI
        cv2.putText(kare, str(sayi), (x + (boy - gen) // 2, y + (boy + yuk) // 2),
                    font, 2, renk, 5, cv2.LINE_AA)
        x += boy + ara
    cv2.putText(kare, "Duyulan: " + ascii_yap(son_metin or "-"), (20, 160),
                font, 0.8, BEYAZ, 2, cv2.LINE_AA)
    cv2.putText(kare, "Ornek: \"iki acil\", \"iki kapan\"", (20, 200),
                font, 0.6, GRI, 1, cv2.LINE_AA)
    return kare


def main():
    SetLogLevel(-1)
    model = Model(modeli_hazirla())
    # Tanıyıcı yalnızca bu ifadeleri arar; bu, doğruluğu çok artırır.
    ifadeler = [f"{s} {k}" for s in SAYILAR for k in ACMA + KAPAMA] + ["[unk]"]
    tanima = KaldiRecognizer(model, ORNEKLEME, json.dumps(ifadeler, ensure_ascii=False))

    ses = queue.Queue()
    arduino = Arduino()
    acik = [False] * 5
    son_metin, son_sayi = "", None

    def mikrofon(veri, kare_sayisi, zaman, durum):
        ses.put(bytes(veri))

    try:
        with sd.RawInputStream(samplerate=ORNEKLEME, blocksize=4000, dtype="int16",
                               channels=1, callback=mikrofon):
            print("Dinleniyor... Örnek: \"iki açıl\"")
            while True:
                while not ses.empty():
                    if tanima.AcceptWaveform(ses.get_nowait()):
                        metin = json.loads(tanima.Result()).get("text", "")
                        if not metin or metin == "[unk]":
                            continue
                        son_metin = metin
                        komut = komutu_coz(metin)
                        print("Duyulan:", metin, "->", komut or "anlaşılmadı")
                        if komut:
                            son_sayi, durum = komut
                            acik[son_sayi - 1] = durum
                            arduino.pin(2 + son_sayi, durum)

                cv2.imshow(PENCERE, ekrani_ciz(acik, son_metin, son_sayi))
                if cv2.waitKey(30) & 0xFF in (ord("q"), 27):
                    break
    finally:
        arduino.kapat()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
