# DEVAM.md arşivleyici: N günden eski "## " bölümlerini aynen arşiv dosyasına taşır (özetlemez, silmez).
# "Karar:" içeren satırlar DEVAM'da kopya olarak kalır. Önce tam yedek, sonra satır doğrulaması.
# Kullanım: python devam_arsiv.py [--devam YOL] [--arsiv KLASÖR] [--bugun YYYY-MM-DD] [--gun 7] [--kuru]
import argparse
import collections
import datetime
import io
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
from triyaj import tarihler  # noqa: E402

SATIR = "Eski kayıtlar: arsiv/ (aynen taşınmış eski bölümler, arsiv/DEVAM-{ay}.md)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--devam", default=os.path.join(ortak.KARIYER, "DEVAM.md"))
    ap.add_argument("--arsiv", default=os.path.join(ortak.KARIYER, "arsiv"))
    ap.add_argument("--bugun", default=None)
    ap.add_argument("--gun", type=int, default=7)
    ap.add_argument("--kuru", action="store_true")
    a = ap.parse_args()
    bugun = datetime.date.fromisoformat(a.bugun) if a.bugun else datetime.date.today()

    with io.open(a.devam, encoding="utf-8", newline="") as f:
        ham = f.read()
    eski_satirlar = ham.split("\n")
    onsoz, bolumler = [], []  # bolum = [baslik_satiri, satirlar...]
    for s in eski_satirlar:
        if s.startswith("## "):
            bolumler.append([s])
        elif bolumler:
            bolumler[-1].append(s)
        else:
            onsoz.append(s)

    tasinacak, kalacak = [], []
    for b in bolumler:
        t = tarihler(b[0], bugun)
        if t and (bugun - max(t)).days > a.gun:
            tasinacak.append((max(t), b))
        else:
            kalacak.append(b)

    arsiv_yolu = os.path.join(a.arsiv, f"DEVAM-{bugun:%Y-%m}.md")
    yedek = os.path.join(os.path.dirname(a.devam), "DEVAM.yedek.md")
    print(f"bölüm: {len(bolumler)}, taşınacak: {len(tasinacak)} (eşik: {a.gun} günden eski, bugün {bugun:%d.%m.%Y})")
    if a.kuru:
        return

    # 1) tam yedek (varsa dokunma)
    if not os.path.exists(yedek):
        shutil.copyfile(a.devam, yedek)
    # 2) arşive aynen ekle (yoksa oluştur; aynı bölüm zaten varsa tekrar ekleme)
    os.makedirs(a.arsiv, exist_ok=True)
    mevcut = ortak.oku(arsiv_yolu) if os.path.exists(arsiv_yolu) else ""
    eklenen = []
    if not mevcut:
        eklenen.append(f"# DEVAM arşivi {bugun:%Y-%m}\n> devam_arsiv.py aynen taşıdı (özetlenmedi). Güncel belge: ../DEVAM.md")
    for _, b in tasinacak:
        blok = "\n".join(b).rstrip("\n")
        if blok not in mevcut:
            eklenen.append(blok)
    if eklenen:
        with io.open(arsiv_yolu, "a", encoding="utf-8", newline="") as f:
            f.write(("" if not mevcut else "\n") + "\n\n".join(eklenen) + "\n")
    # 3) yeni DEVAM: önsöz + kalan bölümler + "Karar:" kopyaları
    kararlar = [s for _, b in tasinacak for s in b if "Karar:" in s]
    yeni = list(onsoz)
    if not any(s.startswith("Eski kayıtlar:") for s in yeni):
        yeni.insert(1, "")
        yeni.insert(2, SATIR.format(ay=f"{bugun:%Y-%m}"))
    for b in kalacak:
        yeni += b
    if kararlar:
        if yeni and yeni[-1] != "":
            yeni.append("")
        yeni.append("## Arşivden kalan kararlar (kopya)")
        yeni += kararlar
    yeni_ham = "\n".join(yeni)
    if yeni_ham != ham:
        with io.open(a.devam, "w", encoding="utf-8", newline="") as f:
            f.write(yeni_ham)

    # 4) doğrulama: her eski satır DEVAM + arşivde (çoklu küme olarak) bulunmalı
    with io.open(a.devam, encoding="utf-8", newline="") as f:
        yeni_s = f.read().split("\n")
    with io.open(arsiv_yolu, encoding="utf-8", newline="") as f:
        arsiv_s = f.read().split("\n")
    with io.open(yedek, encoding="utf-8", newline="") as f:
        yedek_s = f.read().split("\n")
    kalan = collections.Counter(yedek_s) - collections.Counter(yeni_s) - collections.Counter(arsiv_s)
    eksik = [s for s in kalan.elements() if s.strip()]
    print(f"yedek: {len(yedek_s)} satır | yeni DEVAM: {len(yeni_s)} satır | arşiv: {len(arsiv_s)} satır")
    print("taşınan satır:", sum(len(b) for _, b in tasinacak), "| eklenen kopya/başlık satırı:", len(yeni_s) - (len(yedek_s) - sum(len(b) for _, b in tasinacak)))
    print("DOĞRULAMA:", "TAMAM (kayıp satır yok)" if not eksik else f"EKSİK {len(eksik)} satır!")
    for s in eksik[:5]:
        print("  eksik:", s[:100])
    sys.exit(0 if not eksik else 1)


try:
    sys.stdout.reconfigure(encoding="utf-8")
    main()
except SystemExit:
    raise
except Exception as e:
    print("hata:", e)
