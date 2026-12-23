"""
El hareketi algılama
  Açık el (5)  -> el çerçeveye alınır, soldaki kutu YEŞİL olur
  Yumruk       -> kutu KIRMIZI olur
Çıkış: q veya ESC

Kurulum: pip install mediapipe opencv-python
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
from mediapipe.tasks.python import BaseOptions, vision

KAMERA_NO = 0          # Başka bir kamera için 1, 2... deneyin
GEREKEN_KARE = 3       # Titremeyi önlemek için hareketin art arda görülmesi gereken kare sayısı
EKRAN_ORANI = 0.90     # Pencere, ekranın en fazla yüzde kaçını kaplasın (1.0 = tamamı)
PENCERE = "El Algilama (cikis: q)"

MODEL_YOLU = Path(__file__).resolve().parent / "hand_landmarker.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)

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


def hareketi_bul(p):
    """21 el noktasından (piksel) hareketi bulur: 'ACIK', 'YUMRUK' veya None."""
    bilek = p[0]
    # Parmak açıksa ucu, orta eklemine göre bilekten daha uzaktadır.
    acik = [
        math.dist(p[uc], bilek) > math.dist(p[eklem], bilek)
        for uc, eklem in ((8, 6), (12, 10), (16, 14), (20, 18))
    ]
    # Başparmak açıksa ucu, serçe parmağın kökünden uzaklaşır.
    basparmak_acik = math.dist(p[4], p[17]) > math.dist(p[3], p[17])

    if all(acik) and basparmak_acik:
        return "ACIK"
    if not any(acik):
        return "YUMRUK"
    return None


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

    pencere_hazir = False
    kutu_rengi = GRI       # İlk harekete kadar gri
    onceki, sayac = None, 0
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

                hareket, noktalar = None, None
                if sonuc.hand_landmarks:
                    noktalar = [(n.x * gen, n.y * yuk) for n in sonuc.hand_landmarks[0]]
                    hareket = hareketi_bul(noktalar)

                sayac = sayac + 1 if hareket == onceki else 1
                onceki = hareket
                if sayac >= GEREKEN_KARE:
                    if hareket == "ACIK":
                        kutu_rengi = YESIL
                    elif hareket == "YUMRUK":
                        kutu_rengi = KIRMIZI

                if hareket:
                    cerceve_ciz(kare, noktalar, YESIL if hareket == "ACIK" else KIRMIZI)
                kutu_ciz(kare, kutu_rengi)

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
        kamera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
