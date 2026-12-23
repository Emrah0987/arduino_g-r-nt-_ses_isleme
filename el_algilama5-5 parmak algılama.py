"""
El hareketi algılama
  Açık el (5)  -> el çerçeveye alınır, soldaki kutu YEŞİL olur, Arduino pin 13 AÇILIR
  Yumruk       -> kutu KIRMIZI olur, Arduino pin 13 KAPANIR
  1-5 parmak   -> alttaki rakam yeşil olur ve pini açılır; tekrar gösterilince kapanır
                  1->pin 3, 2->pin 4, 3->pin 5, 4->pin 6, 5->pin 7
Çıkış: q veya ESC

Kurulum: pip install mediapipe opencv-python pyserial
Arduino'ya önce el_led.ino yüklenmelidir.
"""
import ctypes
import math
import sys
import time
import tkinter as tk
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
import serial
from mediapipe.tasks.python import BaseOptions, vision
from serial.tools import list_ports

KAMERA_NO = 0          # Başka bir kamera için 1, 2... deneyin
BEKLEME_SN = 0.4       # Sayının kabul edilmesi için elin sabit durması gereken süre
AC_KAPA = True         # True: her gösterişte aç/kapa. False: yalnızca parmak gösterilirken açık
EKRAN_ORANI = 0.90     # Pencere, ekranın en fazla yüzde kaçını kaplasın (1.0 = tamamı)
ARDUINO_PORT = None    # None: otomatik bulur. Bulamazsa elle yazın, örn. "COM3"
PENCERE = "El Algilama (cikis: q)"

MODEL_YOLU = Path(__file__).resolve().parent / "hand_landmarker.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)

# Arduino ve klonlarında kullanılan USB çiplerinin üretici kodları
ARDUINO_USB = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}

# Renkler (BGR)
YESIL = (0, 200, 0)
KIRMIZI = (0, 0, 220)
GRI = (130, 130, 130)
BEYAZ = (255, 255, 255)


def modeli_hazirla():
    """El modelini ilk çalıştırmada indirir, sonra diskten okur."""
    if not MODEL_YOLU.exists():
        print("El modeli indiriliyor (yalnızca ilk seferde)...")
        gecici = MODEL_YOLU.with_suffix(".tmp")
        urllib.request.urlretrieve(MODEL_URL, gecici)
        gecici.replace(MODEL_YOLU)
    return MODEL_YOLU.read_bytes()


def parmak_say(p):
    """21 el noktasından (piksel) açık parmak sayısını bulur: 0-5."""
    bilek = p[0]
    # Parmak açıksa ucu, orta eklemine göre bilekten daha uzaktadır.
    acik = sum(
        math.dist(p[uc], bilek) > math.dist(p[eklem], bilek)
        for uc, eklem in ((8, 6), (12, 10), (16, 14), (20, 18))
    )
    # Yumrukta başparmak dışarıda kalabildiği için tek başına sayılmaz.
    if acik == 0:
        return 0
    # Başparmak açıksa ucu, serçe parmağın kökünden uzaklaşır.
    basparmak_acik = math.dist(p[4], p[17]) > math.dist(p[3], p[17])
    return acik + basparmak_acik


def cerceve_ciz(kare, p, renk, bosluk=25):
    yuk, gen = kare.shape[:2]
    xs, ys = [n[0] for n in p], [n[1] for n in p]
    sol_ust = (max(int(min(xs)) - bosluk, 0), max(int(min(ys)) - bosluk, 0))
    sag_alt = (min(int(max(xs)) + bosluk, gen - 1), min(int(max(ys)) + bosluk, yuk - 1))
    cv2.rectangle(kare, sol_ust, sag_alt, renk, 3)


def kutu_ciz(kare, renk):
    """Ekranın sol tarafındaki durum kutusu."""
    boy = 120
    x, y = 20, (kare.shape[0] - boy) // 2
    cv2.rectangle(kare, (x, y), (x + boy, y + boy), renk, -1)
    cv2.rectangle(kare, (x, y), (x + boy, y + boy), BEYAZ, 2)


def rakamlari_ciz(kare, acik, gosterilen):
    """Alt tarafa 1-5 rakamlarını yazar: açık olan yeşil, kapalı olan gri."""
    boy, ara, font, olcek = 80, 15, cv2.FONT_HERSHEY_SIMPLEX, 2
    x = (kare.shape[1] - 5 * boy - 4 * ara) // 2
    y = kare.shape[0] - boy - 20
    for sayi in range(1, 6):
        cv2.rectangle(kare, (x, y), (x + boy, y + boy), (40, 40, 40), -1)
        if sayi == gosterilen:  # O anda algılanan sayı
            cv2.rectangle(kare, (x, y), (x + boy, y + boy), BEYAZ, 3)
        (gen, yuk), _ = cv2.getTextSize(str(sayi), font, olcek, 5)
        konum = (x + (boy - gen) // 2, y + (boy + yuk) // 2)
        renk = YESIL if acik[sayi - 1] else GRI
        cv2.putText(kare, str(sayi), konum, font, olcek, renk, 5, cv2.LINE_AA)
        x += boy + ara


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


def ekran_boyutu():
    """Ana ekranın piksel boyutunu döndürür."""
    if sys.platform == "win32":
        try:  # Windows ölçeklendirmesi (%150, %200...) boyutu yanıltmasın
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    kok = tk.Tk()
    kok.withdraw()
    boyut = kok.winfo_screenwidth(), kok.winfo_screenheight()
    kok.destroy()
    return boyut


def pencere_olcusu(ekran, kare_gen, kare_yuk):
    """Görüntü oranını bozmadan ekrana sığan (gen, yuk, x, y) değerlerini hesaplar."""
    ekran_gen, ekran_yuk = ekran
    oran = min(ekran_gen / kare_gen, ekran_yuk / kare_yuk) * EKRAN_ORANI
    gen, yuk = round(kare_gen * oran), round(kare_yuk * oran)
    # Alttaki görev çubuğuna yer kalsın diye ortanın biraz üstünde durur.
    return gen, yuk, (ekran_gen - gen) // 2, (ekran_yuk - yuk) // 4


def main():
    ekran = ekran_boyutu()
    ayarlar = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_buffer=modeli_hazirla()),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=0.6,
    )

    kamera = cv2.VideoCapture(KAMERA_NO)
    if not kamera.isOpened():
        raise SystemExit("Kamera açılamadı. Kamera iznini veya KAMERA_NO değerini kontrol edin.")

    # Büyük pencerede net görünsün diye HD iste (desteklenmezse kamera kendi boyutunu kullanır)
    kamera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    kamera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

    arduino = Arduino()
    pencere_hazir = False
    kutu_rengi = GRI       # İlk harekete kadar gri
    onceki, degisim = None, time.monotonic()
    gosterilen = None      # Kabul edilen son sayı; el yokken None
    acik = [False] * 5     # 1-5 rakamlarının durumu
    baslangic, son_ms = time.monotonic(), -1

    try:
        with vision.HandLandmarker.create_from_options(ayarlar) as algilayici:
            while True:
                tamam, kare = kamera.read()
                if not tamam:
                    print("Kameradan görüntü alınamadı.")
                    break

                kare = cv2.flip(kare, 1)  # Ayna görüntüsü
                yuk, gen = kare.shape[:2]
                rgb = cv2.cvtColor(kare, cv2.COLOR_BGR2RGB)
                goruntu = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                # Zaman damgası her karede artmak zorunda
                son_ms = max(int((time.monotonic() - baslangic) * 1000), son_ms + 1)
                sonuc = algilayici.detect_for_video(goruntu, son_ms)

                sayi, noktalar = None, None
                if sonuc.hand_landmarks:
                    noktalar = [(n.x * gen, n.y * yuk) for n in sonuc.hand_landmarks[0]]
                    sayi = parmak_say(noktalar)

                if sayi != onceki:
                    onceki, degisim = sayi, time.monotonic()
                # Sayı değişip yeterince sabit kaldıysa bir kez işlenir
                if sayi != gosterilen and time.monotonic() - degisim >= BEKLEME_SN:
                    gosterilen = sayi
                    if AC_KAPA:
                        if sayi:
                            acik[sayi - 1] = not acik[sayi - 1]
                    else:
                        acik = [n == sayi for n in range(1, 6)]
                    for i, durum in enumerate(acik):
                        arduino.pin(3 + i, durum)
                    if sayi == 5:
                        kutu_rengi = YESIL
                        arduino.pin(13, True)
                    elif sayi == 0:
                        kutu_rengi = KIRMIZI
                        arduino.pin(13, False)

                if sayi in (0, 5):
                    cerceve_ciz(kare, noktalar, YESIL if sayi == 5 else KIRMIZI)
                kutu_ciz(kare, kutu_rengi)
                rakamlari_ciz(kare, acik, gosterilen)

                if not pencere_hazir:
                    p_gen, p_yuk, x, y = pencere_olcusu(ekran, gen, yuk)
                    cv2.namedWindow(PENCERE, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
                    cv2.resizeWindow(PENCERE, p_gen, p_yuk)
                    cv2.moveWindow(PENCERE, x, y)
                    pencere_hazir = True
                cv2.imshow(PENCERE, kare)
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
    finally:
        arduino.kapat()
        kamera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
